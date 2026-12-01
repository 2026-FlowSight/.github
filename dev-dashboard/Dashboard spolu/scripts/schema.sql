create table cluster_run (
  id uuid primary key default gen_random_uuid(),
  finished_at timestamptz not null, win_start timestamptz not null, win_end timestamptz not null,
  params jsonb not null default '{}'
);

create table vehicle (
  id           uuid primary key,              -- = original_id
  first_seen   timestamptz, last_seen timestamptz,
  plate text, color text, vclass text,        -- DEV17 / DEV04 / DEV06
  best_view_id uuid,
  case_file    boolean not null default false -- chráni pred retenciou
);

create table tracklet (
  id uuid primary key default gen_random_uuid(),
  camera text not null, track_id int not null,
  t_in timestamptz not null, t_out timestamptz not null, direction real,
  cluster_run_id uuid not null references cluster_run(id),
  vehicle_id uuid references vehicle(id),
  unique (camera, cluster_run_id, track_id)
);

create table vehicle_sighting (
  id uuid primary key default gen_random_uuid(),
  vehicle_id uuid not null references vehicle(id),
  tracklet_id uuid not null references tracklet(id),
  camera text not null, t_in timestamptz not null, t_out timestamptz not null,
  cluster_run_id uuid not null references cluster_run(id),
  score real, evidence jsonb not null default '{}',
  valid_from timestamptz not null default now(), valid_to timestamptz
);
create index on vehicle_sighting (vehicle_id, t_in);
create index on vehicle_sighting (camera, t_in) where valid_to is null;

create table vehicle_view (
  id uuid primary key,                        -- uuid5(sighting_id|slot)
  sighting_id uuid not null references vehicle_sighting(id),
  vehicle_id  uuid not null references vehicle(id),
  camera text not null,
  slot text not null check (slot in ('0','1','2','3','exit')),
  ts timestamptz not null,
  frame_path text not null, crop_path text not null, dash_path text,
  quality_score real not null, embed_model text not null, embed_dim int not null,
  qdrant_synced_at timestamptz,               -- NULL = čaká na upsert
  unique (sighting_id, slot)
);
create index on vehicle_view (vehicle_id, ts);
create index on vehicle_view (qdrant_synced_at) where qdrant_synced_at is null;
create index vehicle_last_seen_idx on vehicle (last_seen desc nulls last) where best_view_id is not null;
create index vehicle_first_seen_idx on vehicle (first_seen);
create index vehicle_view_slot_idx on vehicle_view (vehicle_id, slot, quality_score desc);

alter table vehicle add constraint vehicle_best_view_fk
foreign key (best_view_id) references vehicle_view(id) deferrable initially deferred;

create or replace function refresh_best_views() returns void language sql as $$
update vehicle v set best_view_id = b.view_id
from (
    select distinct on (vw.vehicle_id) vw.vehicle_id, vw.id as view_id
    from vehicle_view vw
    join vehicle_sighting s on s.id = vw.sighting_id
    where s.valid_to is null
    order by vw.vehicle_id, vw.quality_score desc, vw.ts desc, vw.slot
) b
where b.vehicle_id = v.id and v.best_view_id is distinct from b.view_id;
$$;

create or replace function touch_best_view() returns trigger language plpgsql as $$
begin
  if new.best_view_id is distinct from old.best_view_id then
    update vehicle_view set qdrant_synced_at = null
     where id in (new.best_view_id, old.best_view_id);
  end if;
  return new;
end $$;
create trigger vehicle_best_view_touch after update on vehicle
  for each row execute function touch_best_view();
