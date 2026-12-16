export type Role="viewer"|"operator"|"site_admin";
export interface Capacity {volume?:{total_bytes:number;used_bytes:number;free_bytes:number;minimum_free_bytes:number};site_quota?:{quota_bytes?:number|null;used_bytes?:number;reserved_bytes?:number;remaining_bytes?:number|null;used_percent?:number|null;warning_percent?:number;critical_percent?:number;enabled?:boolean;state?:string};recordings_by_status?:Array<{status:string;count:number;size_bytes:number}>;sampled_at?:string}
export interface CapacitySnapshot {sampled_at:string;volume_total_bytes:number;volume_used_bytes:number;volume_free_bytes:number;indexed_recording_bytes:number;reserved_bytes:number;quota_bytes?:number|null;quota_enabled:boolean}
export interface CapacityHistory {site_id:string;snapshots:CapacitySnapshot[]}
export interface Recording {segment_id:string;device_id:string;started_at:string;ended_at:string;size_bytes:number;sha256:string;codec:string;status:string;protected:boolean;retention_until?:string|null;integrity_status?:string|null;has_active_legal_hold:boolean}
export interface RecordingPage {total:number;limit:number;offset:number;recordings:Recording[]}
export interface EventRecording {segment_id:string;started_at:string;ended_at:string;size_bytes:number;status:string;integrity_status?:string|null}
export interface SiteEvent {event_id:string;device_id:string;event_type:string;severity:string;confidence?:number|null;started_at:string;ended_at?:string|null;summary?:string|null;recording_segments:EventRecording[]}
export interface EventPage {site_id:string;total:number;limit:number;offset:number;events:SiteEvent[]}
export interface RetentionPolicy {event_type:string;severity:string;retention_days:number;updated_at?:string}
export interface LegalHold {hold_id:string;segment_id:string;device_id:string;reason:string;placed_by:string;placed_at:string;released_at?:string|null;release_reason?:string|null}
export interface SiteUser {user_id:string;email:string;display_name:string;role:Role;revoked:boolean;expires_at:string;created_at:string}
export interface AuditEvent {id:number;actor_user_id:string;actor_role:string;action:string;resource_type:string;resource_id?:string|null;details?:Record<string,unknown>;created_at:string}
export interface PtzDevice {device_id:string;name:string;platform:string;revoked:boolean;bound_executor_device_id?:string|null;mode?:string|null;pan_deg?:number|null;tilt_deg?:number|null;status?:string|null;command_id?:string|null;reported_at?:string|null}
export interface PtzList {site_id:string;devices:PtzDevice[]}
export interface DeviceHealth{device_id:string;name:string;platform:string;revoked:boolean;state:"online"|"offline"|"revoked"|"never_seen";last_seen_at?:string|null;last_heartbeat_at?:string|null;heartbeat_age_seconds?:number|null;network_type?:string|null;camera_status?:string|null;recording_status?:string|null;ai_status?:string|null;ptz_status?:string|null;battery_percent?:number|null;problems:string[];token_expires_at?:string|null;created_at?:string}
export interface DeviceList{site_id:string;devices:DeviceHealth[]}
export interface BufferedSegment{segment_id:string;device_id:string;started_at?:string|null;size_bytes:number;status:string;legal_hold:boolean;near_event:boolean}
export interface BufferedReport{site_id:string;sampled_segments:number;protected:{count:number;bytes:number;segments:BufferedSegment[]};ordinary:{count:number;bytes:number;note:string};sampled_at:string}
