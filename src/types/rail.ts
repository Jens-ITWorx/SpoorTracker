export type TrainStatus = "scheduled" | "running" | "moving" | "at_station" | "arrived" | "cancelled";
export type TrainType = "IC" | "L" | "S" | "P" | "INT";

export interface Stop {
  stationId: string;
  stationName: string;
  arrivalTime?: string;
  departureTime?: string;
  platform: string;
  isPassed: boolean;
  delay: number;
  lat?: number;
  lon?: number;
}

export interface Leg {
  id: string;
  vehicleId: string;
  trainType: string;
  from: string;
  to: string;
  departureTime: string;
  arrivalTime: string;
  platform: string;
  delay: number;
  delay_seconds?: number;
  delay_minutes?: number;
  canceled: boolean;
  stops: Stop[];
}

export interface LiveTrain {
  id: string;
  service_id?: string;
  serviceId?: string;
  trainNum: string;
  type: string;
  from: string;
  to: string;
  direction: string;
  platform: string;
  delay: number;
  delay_seconds?: number;
  delay_minutes?: number;
  canceled: boolean;
  time: string;
  status: string;
  lat: number;
  lon: number;
  occupancy: string;
  active: boolean;
  origin?: string;
  destination?: string;
  origin_name?: string;
  destination_name?: string;
  dest_name?: string;
  board_station?: string;
  occupancy_source?: string;
  position_source?: string;
  position_confidence?: string;
  runtimeId?: string;
  vehicleId?: string;
  vehicle_id?: string;
  train_id?: string;
  name?: string;
  tripDate?: string;
  sched_arr?: string;
  previous_stop?: string;
  next_stop?: string;
  sched_dep_ts?: number;
  sched_arr_ts?: number;
  departure_time?: string;
  route?: string;
  raw?: UnsafeBackendPayload;
}

export interface Train extends LiveTrain {
  stops?: TrainStop[];
}

export interface Disruption {
  id: string;
  title?: string;
  description?: string;
  severity?: string;
  active?: boolean;
  type?: string;
  startedAt?: string;
  endedAt?: string;
  affectedStations?: string[];
  affectedLines?: string[];
}

export interface TrainStop {
  seq: number;
  station: string;
  station_id: string;
  lat: number;
  lon: number;
  sched_arr?: string;
  sched_dep?: string;
  sched_arr_ts?: number;
  sched_dep_ts?: number;
  actual_arr_ts?: number;
  actual_dep_ts?: number;
  arr_delay_s: number;
  dep_delay_s: number;
  arr_delay_min: number;
  dep_delay_min: number;
  delay_change_min: number;
  dwell_time_min?: number;
  left: boolean;
  dep_canceled: boolean;
  arr_canceled: boolean;
  is_extra: boolean;
  platform_sched: string;
  platform_actual: string;
  platform_changed: boolean;
  occupancy: string;
}

export interface TrainComposition {
  units: TrainWagon[];
  unit_count: number;
  segment_count: number;
  total_seats_1: number;
  total_seats_2: number;
  total_standing: number;
  total_capacity: number;
  has_bike: boolean;
  has_toilet: boolean;
  has_ac: boolean;
  has_bar: boolean;
  has_prm: boolean;
  has_quiet_zone: boolean;
  traction_types: string[];
  material_summary: string;
  source: 'live' | 'cache' | 'unavailable';
}

export interface TrainWagon {
  order: number;
  segment: number;
  material: string;
  material_sub: string;
  material_num: string;
  orientation: string;
  traction_type: string;
  seats_1: number;
  seats_2: number;
  standing: number;
  capacity: number;
  has_bike: boolean;
  has_toilet: boolean;
  has_ac: boolean;
  has_bar: boolean;
  has_prm: boolean;
  has_quiet: boolean;
  has_outlets: boolean;
  has_first_class: boolean;
}

export interface TrainFacilities {
  has_bike: boolean;
  has_toilet: boolean;
  has_ac: boolean;
  has_bar: boolean;
  has_prm: boolean;
  has_quiet_zone: boolean;
  total_capacity: number;
  seats_1: number;
  seats_2: number;
  wagons: number;
  material: string;
  traction: string;
}

export interface TrainDetail {
  service_id: string;
  trip_date: string;
  train_type: string;
  shortname: string;
  direction: string;
  origin: string;
  destination: string;
  live: {
    status: 'scheduled' | 'running' | 'arrived';
    progress_pct: number;
    current_stop: string | null;
    next_stop: string | null;
    current_delay_min: number;
    left_count: number;
    total_stops: number;
  };
  stops: TrainStop[];
  composition: TrainComposition;
  facilities: TrainFacilities;
  alerts: Array<{ header: string; body: string }>;
  travel_times: {
    planned_min: number;
    actual_min: number;
    difference_min: number;
  };
  insights: {
    sample_size: number;
    problem_stops: UnsafeBackendPayload[];
    recovery_stops: UnsafeBackendPayload[];
    delay_generators: UnsafeBackendPayload[];
    delay_absorbers: UnsafeBackendPayload[];
    by_weekday: UnsafeBackendPayload[];
    by_hour: UnsafeBackendPayload[];
  };
  reliability: number | null;
  timestamp: string;
}

// Legacy compat
export interface TrainDetails {
  vehicle: {
    id: string;
    service_id: string;
    train_type: string;
    live: UnsafeBackendPayload;
    composition: UnsafeBackendPayload;
  };
  route: {
    stops: Stop[];
    stop_count: number;
    alerts: UnsafeBackendPayload[];
  };
  history: {
    summary: {
      total: number;
      pct_on_time: number;
    };
  };
}

export interface Station {
  id: string;
  name: string;
  display_name?: string;
  lat: number;
  lon: number;
  reliability_score?: number;
}

export interface Connection {
  id: string;
  from: string;
  to: string;
  departureTime: string;
  arrivalTime: string;
  duration: string;
  duration_min: number;
  delay: number;
  delay_min: number;
  transfers: number;
  status: string;
  reliability_score: number;
  legs: Leg[];
}
