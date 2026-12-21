"""profile-service use cases: own profile (FR-IDN-004/005), public profile (NFR-PLT-SEC-008), catalogues,
and the identity read model kept current from identity events (AGN-DOC-18)."""
import json
import random
import uuid
from typing import Any

from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import ProfileSettings

SERVICE = "profile-service"
LANGS = ("en", "hi", "kn", "te", "ta")
log = get_logger(__name__)


def localised(names: dict[str, str], lang: str) -> str:
    return names.get(lang) or names.get("en") or next(iter(names.values()), "")


class ProfileService:
    def __init__(self, settings: ProfileSettings, redis) -> None:
        self.s, self.redis = settings, redis

    # ------------------------------------------------------------------ cache helpers (AGN-DOC-11 §3)
    async def _cache_get(self, key: str) -> Any | None:
        try:
            raw = await self.redis.get(key)
            return json.loads(raw) if raw else None
        except Exception:
            return None

    async def _cache_set(self, key: str, value: Any, ttl: int) -> None:
        try:
            await self.redis.set(key, json.dumps(value), ex=ttl)
        except Exception as exc:
            log.warning("cache_write_failed", key=key, error=repr(exc))

    async def _invalidate(self, user_id: str) -> None:
        try:
            await self.redis.delete(f"agn:profile:profile:{user_id}")
        except Exception as exc:
            log.warning("cache_invalidate_failed", error=repr(exc))

    # ------------------------------------------------------------------ reads
    async def _load(self, session: AsyncSession, user_id: str) -> dict[str, Any] | None:
        row = (await session.execute(text(
            "SELECT p.user_id, p.display_name, p.preferred_language, p.district_code, d.state_code, "
            "d.names AS district_names, ST_Y(p.location::geometry) AS lat, ST_X(p.location::geometry) AS lon, "
            "p.share_exact_location, p.land_size_acres, p.roles, p.row_version, p.updated_at "
            "FROM profiles p LEFT JOIN districts d ON d.code = p.district_code WHERE p.user_id = :u"),
            {"u": uuid.UUID(user_id)})).first()
        if row is None:
            return None
        crops = (await session.execute(text("SELECT crop_code FROM profile_crops WHERE user_id = :u ORDER BY 1"),
                                       {"u": row.user_id})).scalars().all()
        expertise = (await session.execute(text("SELECT crop_code FROM expert_expertise WHERE user_id = :u ORDER BY 1"),
                                           {"u": row.user_id})).scalars().all()
        return {
            "user_id": str(row.user_id), "display_name": row.display_name,
            "language": row.preferred_language.lower(), "state_code": row.state_code,
            "district_code": row.district_code, "district_names": row.district_names,
            "location": {"lat": row.lat, "lon": row.lon} if row.lat is not None else None,
            "share_exact_location": row.share_exact_location,
            "land_size_acres": float(row.land_size_acres) if row.land_size_acres is not None else None,
            "roles": sorted(r.lower() for r in row.roles), "crop_codes": list(crops),
            "expertise_crop_codes": list(expertise), "version": row.row_version,
        }

    async def get_own(self, session: AsyncSession, user_id: str) -> dict[str, Any]:
        cached = await self._cache_get(f"agn:profile:profile:{user_id}")
        if cached:
            return cached
        prof = await self._load(session, user_id)
        if prof is None:
            raise AgnError("PLT_NOT_FOUND", "Your profile is still being created. Try again in a moment.")
        ttl = int(self.s.profile_cache_ttl_s * random.uniform(0.9, 1.1))  # jitter against stampedes
        await self._cache_set(f"agn:profile:profile:{user_id}", prof, ttl)
        return prof

    async def get_public(self, session: AsyncSession, user_id: str, lang: str) -> dict[str, Any]:
        prof = await self._load(session, user_id)
        if prof is None:
            raise AgnError("PLT_NOT_FOUND")
        out = {k: prof[k] for k in ("user_id", "display_name", "district_code", "state_code", "crop_codes",
                                    "expertise_crop_codes")}
        out["district_name"] = localised(prof["district_names"], lang) if prof["district_names"] else None
        if prof["share_exact_location"] and prof["location"]:
            out["location"] = prof["location"]  # opt-in only (NFR-PLT-SEC-008)
        return out

    # ------------------------------------------------------------------ update (UC-IDN-03)
    async def update_own(self, session: AsyncSession, user_id: str, changes: dict[str, Any],
                         if_match: int | None) -> dict[str, Any]:
        uid = uuid.UUID(user_id)
        row = (await session.execute(text("SELECT row_version, roles FROM profiles WHERE user_id = :u FOR UPDATE"),
                                     {"u": uid})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND")
        if if_match is not None and if_match != row.row_version:
            raise AgnError("PLT_CONFLICT")
        sets, params = [], {"u": uid}
        for field, column in (("display_name", "display_name"), ("share_exact_location", "share_exact_location"),
                              ("land_size_acres", "land_size_acres")):
            if field in changes:
                sets.append(f"{column} = :{field}")
                params[field] = changes[field]
        if "language" in changes:
            sets.append("preferred_language = CAST(:language AS language)")
            params["language"] = changes["language"].upper()
        if "district_code" in changes:
            if changes["district_code"] is not None:
                ok = (await session.execute(text("SELECT 1 FROM districts WHERE code = :c"),
                                            {"c": changes["district_code"]})).first()
                if not ok:
                    raise AgnError("PLT_VALIDATION_FAILED", "Choose a district from the list.",
                                   details=[{"field": "district_code", "reason": "NOT_IN_CATALOGUE"}])
            sets.append("district_code = :district_code")
            params["district_code"] = changes["district_code"]
        if "location" in changes:
            loc = changes["location"]
            if loc is None:
                sets.append("location = NULL")
            else:
                sets.append("location = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography")
                params.update(lat=loc["lat"], lon=loc["lon"])
        if "crop_codes" in changes:
            await self._replace_crops(session, "profile_crops", uid, changes["crop_codes"], "crop_codes")
        if "expertise_crop_codes" in changes:
            if "EXPERT" not in row.roles:
                raise AgnError("PLT_FORBIDDEN", "Only verified experts can set expertise.")
            await self._replace_crops(session, "expert_expertise", uid, changes["expertise_crop_codes"],
                                      "expertise_crop_codes")
        sets.append("row_version = row_version + 1")
        await session.execute(text(f"UPDATE profiles SET {', '.join(sets)} WHERE user_id = :u"), params)
        prof = await self._load(session, user_id)
        assert prof is not None
        await add_event(session, "profile.profile.updated.v1", SERVICE, user_id, {
            "user_id": user_id, "profile_version": prof["version"], "language": prof["language"],
            "state_code": prof["state_code"] or "", "district_code": prof["district_code"] or "",
            "crop_ids": prof["crop_codes"], "expertise_crop_ids": prof["expertise_crop_codes"]})
        await self._invalidate(user_id)
        return prof

    async def _replace_crops(self, session: AsyncSession, table: str, uid: uuid.UUID, codes: list[str],
                             field: str) -> None:
        codes = sorted(set(codes))
        if codes:
            known = set((await session.execute(text("SELECT code FROM crops WHERE code = ANY(:c)"),
                                               {"c": codes})).scalars())
            unknown = [c for c in codes if c not in known]
            if unknown:  # FR-IDN-004: crops limited to the catalogue
                raise AgnError("PLT_VALIDATION_FAILED", "Choose crops from the list.",
                               details=[{"field": field, "reason": f"NOT_IN_CATALOGUE:{c}"} for c in unknown])
        await session.execute(text(f"DELETE FROM {table} WHERE user_id = :u"), {"u": uid})
        if codes:
            await session.execute(text(f"INSERT INTO {table} (user_id, crop_code) SELECT :u, unnest(CAST(:c AS varchar[]))"),
                                  {"u": uid, "c": codes})

    # ------------------------------------------------------------------ catalogues (API-03-004/005)
    async def crops(self, session: AsyncSession, lang: str) -> list[dict[str, Any]]:
        key = f"agn:profile:catalogue:crops:{lang}"
        if (cached := await self._cache_get(key)) is not None:
            return cached
        rows = await session.execute(text("SELECT code, names, in_disease_scope, in_market_scope FROM crops ORDER BY code"))
        items = [{"code": r.code, "name": localised(r.names, lang), "names": r.names,
                  "in_disease_scope": r.in_disease_scope, "in_market_scope": r.in_market_scope} for r in rows]
        await self._cache_set(key, items, self.s.catalogue_cache_ttl_s)
        return items

    async def districts(self, session: AsyncSession, lang: str, state: str | None) -> list[dict[str, Any]]:
        key = f"agn:profile:catalogue:districts:{lang}"
        items = await self._cache_get(key)
        if items is None:
            rows = await session.execute(text(
                "SELECT code, state_code, names, ST_Y(centroid::geometry) AS lat, ST_X(centroid::geometry) AS lon "
                "FROM districts ORDER BY state_code, names->>'en'"))
            items = [{"code": r.code, "state_code": r.state_code, "name": localised(r.names, lang),
                      "centroid": {"lat": r.lat, "lon": r.lon}} for r in rows]
            await self._cache_set(key, items, self.s.catalogue_cache_ttl_s)
        return [i for i in items if state is None or i["state_code"] == state.upper()]

    # ------------------------------------------------------------------ identity read model (consumers)
    async def on_registered(self, session: AsyncSession, data: dict[str, Any]) -> None:
        await session.execute(text(
            "INSERT INTO profiles (user_id, display_name, preferred_language, roles) "
            "VALUES (:u, :n, CAST(:l AS language), CAST(:r AS user_role[])) ON CONFLICT (user_id) DO NOTHING"),
            {"u": uuid.UUID(data["user_id"]), "n": (data.get("display_name") or "Farmer")[:80],
             "l": data["language"].upper() if data["language"] in LANGS else "EN",
             "r": [r.upper() for r in data["roles"]]})

    async def on_roles(self, session: AsyncSession, data: dict[str, Any]) -> None:
        """identity.role.changed.v1 (keyed by user_id, so events for one user arrive in order)."""
        await session.execute(text("UPDATE profiles SET roles = CAST(:r AS user_role[]) WHERE user_id = :u"),
                              {"u": uuid.UUID(data["user_id"]), "r": [r.upper() for r in data["roles"]]})
        if "expert" not in data["roles"]:
            await session.execute(text("DELETE FROM expert_expertise WHERE user_id = :u"),
                                  {"u": uuid.UUID(data["user_id"])})
        await self._invalidate(data["user_id"])

    async def on_deleted(self, session: AsyncSession, data: dict[str, Any]) -> None:
        """BR-IDN-007: profile, crops and location are deleted."""
        await session.execute(text("DELETE FROM profiles WHERE user_id = :u"), {"u": uuid.UUID(data["user_id"])})
        await self._invalidate(data["user_id"])
