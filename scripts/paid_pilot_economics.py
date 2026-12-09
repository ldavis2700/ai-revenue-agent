"""Offline paid-pilot cost planning; no payment, permission or execution authority."""


def plan_pilot(*, price_cents, fee_bps, fixed_fee_cents, tools_cents,
               usage_minutes, usage_cents_per_minute, hourly_labor_cents,
               delivery_minutes, acquisition_minutes, revision_minutes,
               support_minutes, reserve_cents):
    """Conservative integer-cent estimate, compatible with opportunity intake.

    All cost/time inputs must be explicit, including zero. Reserve is an
    estimated cost, not a refund receipt. No revenue or funding is verified.
    """
    values = dict(locals())
    for name, value in values.items():
        if type(value) is not int or not 0 <= value <= 100_000_000:
            raise ValueError(f'{name}_invalid')
    if not price_cents or fee_bps > 10_000:
        raise ValueError('price_or_fee_invalid')
    def labor(minutes):
        return (minutes * hourly_labor_cents + 59) // 60
    fee = (price_cents * fee_bps + 9999) // 10_000 + fixed_fee_cents
    delivery = fee + tools_cents + reserve_cents + labor(
        delivery_minutes + revision_minutes + support_minutes)
    inference = usage_minutes * usage_cents_per_minute
    cac = labor(acquisition_minutes)
    total = delivery + inference + cac
    minutes = delivery_minutes + acquisition_minutes + revision_minutes + support_minutes
    return {
        'contract_value_cents': price_cents,
        'delivery_cost_cents': delivery,
        'inference_cost_cents': inference,
        'cac_cents': cac,
        'total_projected_cost_cents': total,
        'projected_contribution_cents': price_cents - total,
        'positive_contribution': total < price_cents,
        'meets_50_percent_margin': 2 * total <= price_cents,
        'total_labor_minutes': minutes,
        'evidence_status': 'projected_not_collected',
        'execution_gate': 'planning_only',
    }


def draft_intake_cost_fields(existing, **cost_inputs):
    """Return projection fields only, without mutating or authorizing intake.

    Existing cost fields must agree; do not add fees a second time or silently
    replace a prior estimate. The caller still needs all intake evidence and
    approval gates. Never use these values as receipt or actual cost fields.
    """
    if type(existing) is not dict:
        raise ValueError('existing_intake_invalid')
    plan = plan_pilot(**cost_inputs)
    # Retain the existing gross price ceiling; never substitute a net estimate
    # for payout_cents, which is also the proposal authorization boundary.
    gross = cost_inputs['price_cents']
    fee = ((gross * cost_inputs['fee_bps'] + 9999)
           // 10_000 + cost_inputs['fixed_fee_cents'])
    expected_payout = gross - fee
    if expected_payout <= 0:
        raise ValueError('estimated_net_payout_cents_invalid')
    if 'payout_cents' in existing and (
            type(existing['payout_cents']) is not int
            or existing['payout_cents'] != gross):
        raise ValueError('payout_cents_conflict')
    if 'estimated_net_payout_cents' in existing and (
            type(existing['estimated_net_payout_cents']) is not int
            or existing['estimated_net_payout_cents'] != expected_payout):
        raise ValueError('estimated_net_payout_cents_conflict')
    minutes = plan['total_labor_minutes']
    if not 1 <= minutes <= 600_000:
        raise ValueError('human_operating_hours_invalid')
    fields = {key: plan[key] for key in ('contract_value_cents',
              'delivery_cost_cents', 'inference_cost_cents', 'cac_cents')}
    fields['human_operating_hours'] = minutes / 60
    fields['estimated_net_payout_cents'] = expected_payout
    for key, value in fields.items():
        if key in existing and (type(existing[key]) not in (int, float)
                                or existing[key] != value):
            raise ValueError(f'{key}_conflict')
    return fields
