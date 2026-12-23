/** Response shapes as the services return them (see each service's *_json builder). */
import type { Role } from './api'

export interface Profile {
  user_id: string
  display_name: string
  language: string
  state_code: string | null
  district_code: string | null
  district_names: Record<string, string> | null
  location: { lat: number; lon: number } | null
  share_exact_location: boolean
  land_size_acres: number | null
  roles: Role[]
  crop_codes: string[]
  expertise_crop_codes: string[]
  version: number
}

export interface Crop { code: string; name: string; in_disease_scope: boolean; in_market_scope: boolean }
export interface District { code: string; state_code: string; name: string; lat: number; lon: number }

export interface Market {
  market_id: number
  code: string
  name: string
  district_code: string
  location: { lat: number; lon: number }
  distance_km: number | null
  commodities: string[]
  provisional: boolean
}
export interface Commodity { commodity_id: number; crop_code: string; agmarknet_name: string; unit: string }

export interface LatestPrice {
  series_id: string | null
  market: { code: string; name: string }
  crop_code: string
  trade_date: string | null
  modal?: number
  min?: number
  max?: number
  arrivals_t?: number | null
  change_day_pct?: number | null
  change_week_pct?: number | null
  stale: boolean
  last_date: string | null
  distance_km?: number | null
}
export interface PriceList { items: LatestPrice[]; unit: string; attribution: string }

export interface HistoryPoint { period: string; modal: number; arrivals_t: number | null; trading_days: number }
export interface PriceHistory { series_id: string; granularity: string; unit: string; points: HistoryPoint[]; attribution: string }

export interface HorizonPoint { step: number; period: string; mean: number; lo80: number; hi80: number; lo95: number; hi95: number }
export interface Forecast {
  series_id: string
  granularity: 'weekly' | 'monthly'
  model: string
  model_version: string
  trained_at: string
  mase: number
  baseline: boolean
  outdated: boolean
  unit: string
  horizon: HorizonPoint[]
  explanation: string
}

export interface Alert {
  alert_id: string
  series_id: string
  crop_code: string
  market_code: string
  direction: 'above' | 'below'
  threshold: number
  status: 'active' | 'triggered' | 'paused' | 'expired'
  last_price: number | null
  triggered_at: string | null
  expires_at: string | null
}

export type DiagnosisStatus = 'received' | 'queued' | 'processing' | 'diagnosed' | 'healthy' | 'unsure' | 'rejected' | 'failed'
export interface Passage { title: string; publisher: string; section?: string; text: string; translated?: boolean; language?: string }
export interface Diagnosis {
  diagnosis_id: string
  status: DiagnosisStatus
  crop_hint: string | null
  top_class: string | null
  confidence: number | null
  rejection_reason: string | null
  model_version: string | null
  created_at: string
  processed_at: string | null
  top3?: { class_code: string; probability: number; name: string }[]
  retake_tip?: string
  ask_expert?: boolean
  guidance?: { available: boolean; passages: Passage[]; notice?: string | null }
}

export interface Post {
  post_id: string
  author_id: string | null
  title: string
  body: string
  language: string
  crop_codes: string[]
  district_code: string | null
  image_media_ids: string[]
  status: string
  score: number
  comment_count: number
  verified_count: number
  edited: boolean
  created_at: string
  my_vote: -1 | 0 | 1 | null
}
export interface Comment {
  comment_id: string
  post_id: string
  parent_id: string | null
  author_id: string | null
  body: string
  status: string
  score: number
  verified: boolean
  verified_by: string | null
  created_at: string
  my_vote: -1 | 0 | 1 | null
  replies: Comment[]
}
export interface PostDetail extends Post { comments: Comment[] }

export type DealerCategory = 'seed' | 'fertiliser' | 'pesticide' | 'equipment'
export interface Dealer {
  dealer_id: string
  user_id: string
  shop_name: string
  address: string
  district_code: string
  location: { lat: number; lon: number }
  categories: DealerCategory[]
  opening_hours: Record<string, string[][]> | null
  open_now: boolean | null
  photo_media_ids: string[]
  verified: boolean
  verification: 'current' | 'expired' | 'none'
  rating: { bayes: number; count: number; mean: number | null }
  distance_km?: number
}
export interface DealerSearch { origin: { lat: number; lon: number; source: string }; radius_km: number; items: Dealer[] }
export interface Review {
  review_id: string
  dealer_id: string
  farmer_id: string
  rating: number
  text: string | null
  created_at: string
  reply: { text: string; created_at: string } | null
}

export interface Conversation {
  conversation_id: string
  kind: 'direct' | 'group'
  title: string | null
  other_user_id: string | null
  last_message_at: string | null
  last_seq: number
  unread: number
  last_message: { type: string; text: string | null; sender_id: string; deleted: boolean } | null
}
export interface Message {
  message_id: string
  conversation_id: string
  seq: number
  sender_id: string
  client_message_id?: string
  message_type: string
  content: { text?: string | null; media_id?: string | null; transcript?: string; card?: Record<string, unknown> | null }
  status?: string
  tombstone?: boolean
  sent_at: string
  pending?: boolean
}

export interface Notification {
  notification_id: string
  type: string
  title: string
  body: string
  link: string | null
  count: number
  read: boolean
  created_at: string
}

export interface Citation { index: number; document_id: string; title: string; publisher: string; section?: string }

// RC-038: weather, soil and crop statistics beside the prices
export interface WeatherDay {
  day: string; temp_max_c: number | null; temp_min_c: number | null; precipitation_mm: number | null; rain_mm: number | null
  precipitation_h: number | null; et0_mm: number | null; radiation_mj_m2: number | null; wind_max_kmh: number | null
  soil_moisture_0_7: number | null; soil_moisture_7_28: number | null
}
export interface Weather {
  market: { code: string; name: string }; observed: WeatherDay[]; forecast: WeatherDay[]; attribution: string
  summary: { rain_last_30d_mm: number | null; rain_normal_30d_mm: number | null; rain_next_16d_mm: number | null; et0_next_16d_mm: number | null; hot_days_next_16d: number }
}
export interface Soil {
  market: { code: string; name: string }; properties: Record<string, Record<string, number | string | null>>; attribution: string
  summary: { ph: number | null; reaction: 'acidic' | 'neutral' | 'alkaline' | null; clay_pct: number | null; sand_pct: number | null; organic_carbon_g_kg: number | null; texture: 'clayey' | 'sandy' | 'loamy' | null; nitrogen_g_kg: number | null; cec_cmol_kg: number | null }
}
export interface CropStat { crop: string; season: string; year: string; scope: 'national' | 'state' | 'district'; state: string | null; district?: string | null; area_kha: number | null; production_kt: number | null; yield_kg_ha: number | null }
export interface Production { commodity: string; state?: string | null; district?: string | null; items: CropStat[]; attribution: string }
