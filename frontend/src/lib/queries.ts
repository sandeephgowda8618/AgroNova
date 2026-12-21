import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError, api } from './api'
import type { Crop, District, PriceList, Profile } from './types'

export function useProfile() {
  return useQuery({
    queryKey: ['profile'], queryFn: () => api.get<Profile>('profiles/me'), staleTime: 5 * 60_000,
    // Right after registration the profile is still being created from the identity event (404 PLT_NOT_FOUND):
    // keep asking for about 15 s instead of showing a nameless home page until the next reload.
    retry: (n, err) => (err instanceof ApiError && err.code === 'PLT_NOT_FOUND' ? n < 15 : n < 1),
    retryDelay: 1000,
  })
}

export function useCrops() {
  const { i18n } = useTranslation()
  return useQuery({
    queryKey: ['catalogue', 'crops', i18n.language],
    queryFn: async () => (await api.get<{ items: Crop[] }>('catalogue/crops', { lang: i18n.language })).items,
    staleTime: 24 * 3600_000,
  })
}

export function useDistricts() {
  const { i18n } = useTranslation()
  return useQuery({
    queryKey: ['catalogue', 'districts', i18n.language],
    queryFn: async () => (await api.get<{ items: District[] }>('catalogue/districts', { lang: i18n.language })).items,
    staleTime: 24 * 3600_000,
  })
}

/** Crop display name from the localised catalogue, falling back to a capitalised code. */
export function useCropName() {
  const crops = useCrops()
  return (code: string) => crops.data?.find((c) => c.code === code)?.name ?? code.charAt(0).toUpperCase() + code.slice(1)
}

export function useLatestPrices(crop: string | undefined, loc: { lat: number; lon: number } | null | undefined, market?: string) {
  return useQuery({
    queryKey: ['prices', 'latest', crop, market, loc?.lat, loc?.lon],
    queryFn: () => api.get<PriceList>('prices/latest', { commodity: crop, market, lat: loc?.lat, lon: loc?.lon }),
    enabled: !!crop && (!!market || !!loc),
  })
}

export interface PublicProfile { user_id: string; display_name: string; district_name: string | null; crop_codes: string[]; expertise_crop_codes: string[] }

/** Public profile (district-level only, NFR-PLT-SEC-008), cached per user. */
export function usePerson(userId: string | null | undefined) {
  return useQuery({
    queryKey: ['person', userId],
    queryFn: () => api.get<PublicProfile>(`profiles/${userId}`),
    enabled: !!userId,
    staleTime: 30 * 60_000,
    retry: false,
  })
}
