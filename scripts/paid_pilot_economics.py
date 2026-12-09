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
