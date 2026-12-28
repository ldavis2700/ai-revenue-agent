-- Disposable CI PostgreSQL only. No real receipt or production write.
begin;
do $$
declare r text; p text;
begin
  foreach r in array array['anon','authenticated'] loop
    foreach p in array array['SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER'] loop
      if has_table_privilege(r,'public.stripe_invoice_reconciliation_holds',p) then
        raise exception 'Unexpected hold privilege: % %',r,p;
      end if;
    end loop;
  end loop;
  if not (select relrowsecurity from pg_class where oid='public.stripe_invoice_reconciliation_holds'::regclass) then
    raise exception 'RLS must be enabled';
  end if;
  foreach p in array array['UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER'] loop
    if has_table_privilege('service_role','public.stripe_invoice_reconciliation_holds',p) then
      raise exception 'Hold must be append-only: %',p;
    end if;
  end loop;
end $$;
set local role service_role;
insert into public.stripe_invoice_reconciliation_holds
(processor_event_id,property_id,invoice_id,event_type,reported_amount_minor,reported_currency,reason,body_sha256)
values ('evt_ci_hold','003','in_ci_hold','invoice.paid',9900,'usd','independent_processor_reconciliation_required',repeat('a',64))
on conflict (processor_event_id) do nothing;
insert into public.stripe_invoice_reconciliation_holds
(processor_event_id,property_id,invoice_id,event_type,reported_amount_minor,reported_currency,reason,body_sha256)
values ('evt_ci_hold','003','in_ci_hold','invoice.paid',123,'usd','independent_processor_reconciliation_required',repeat('b',64))
on conflict (processor_event_id) do nothing;
do $$ begin
  if (select count(*) from public.stripe_invoice_reconciliation_holds where processor_event_id='evt_ci_hold') <> 1 or
     not exists(select 1 from public.stripe_invoice_reconciliation_holds where processor_event_id='evt_ci_hold' and reported_amount_minor=9900 and body_sha256=repeat('a',64)) then
    raise exception 'Replay changed original hold';
  end if;
  begin
    update public.stripe_invoice_reconciliation_holds set reported_amount_minor=1 where processor_event_id='evt_ci_hold';
    raise exception 'UPDATE unexpectedly permitted';
  exception when insufficient_privilege then null; end;
  begin
    delete from public.stripe_invoice_reconciliation_holds where processor_event_id='evt_ci_hold';
    raise exception 'DELETE unexpectedly permitted';
  exception when insufficient_privilege then null; end;
  begin
    insert into public.stripe_invoice_reconciliation_holds
      (processor_event_id,property_id,invoice_id,event_type,reason,body_sha256)
    values ('evt_ci_foreign','002','in_ci_hold','invoice.paid','independent_processor_reconciliation_required',repeat('a',64));
    raise exception 'Foreign property unexpectedly permitted';
  exception when check_violation then null; end;
end $$;
reset role;
do $$ begin
  if exists(select 1 from public.verified_revenue_events where processor_event_id='evt_ci_hold') or
     exists(select 1 from public.paid_fulfillment_queue where processor_event_id='evt_ci_hold') then
    raise exception 'Hold must not create revenue or fulfillment';
  end if;
end $$;
rollback;
