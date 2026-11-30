-- Run in Supabase SQL Editor (after schema.sql). Safe to re-run.

create table if not exists devices (
  device_id         text primary key,                 -- e.g. 'pita-1'
  plant_name        text not null default 'Pita',
  -- calibration: raw ADC value that means 0% / 100% (set from your own sensor readings)
  moisture_dry      int  not null default 3000,       -- sensor in air   -> 0% moisture
  moisture_wet      int  not null default 1300,       -- sensor in water -> 100% moisture
  light_dark        int  not null default 200,        -- covered         -> 0% light
  light_bright      int  not null default 3500,       -- bright light    -> 100% light
  firmware          text,
  ip                text,
  rssi              int,
  last_connected_at timestamptz,                      -- last "connected" message
  last_seen_at      timestamptz,                      -- last message of any kind (heartbeat)
  created_at        timestamptz not null default now()
);

create table if not exists sensor_readings (
  id            bigint generated always as identity primary key,
  device_id     text not null references devices(device_id) on delete cascade,
  moisture_raw  int  not null,
  light_raw     int  not null,
  moisture_pct  real,                                 -- derived using calibration at time of reading
  light_pct     real,
  rssi          int,
  created_at    timestamptz not null default now()
);
create index if not exists sensor_readings_device_time
  on sensor_readings (device_id, created_at desc);

alter table devices         enable row level security;
alter table sensor_readings enable row level security;

insert into devices (device_id) values ('pita-1') on conflict do nothing;
