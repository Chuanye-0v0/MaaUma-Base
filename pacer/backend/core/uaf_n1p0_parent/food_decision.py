"""Offline UAF meal advice for the confirmed +10/+30 event; no clicks or settings."""
def food_advice(*,vitality,capacity,free_dates,items_at_level):
    """Return 1 or 2 for the known small and large portions, or None for missing fields.
    free_dates includes the next usable day and excludes all planned races. This proposal
    assumes the next free action can actually be used for treatment. Do not use with
    a different event, a different reward schedule or during an unavailable-clinic period.
    """
    if any(type(x)is not int for x in (vitality,capacity,free_dates,items_at_level)):
        return None
    if not 0<=vitality<=capacity or capacity<=0 or not 0<=items_at_level<=15 or free_dates<1:
        return None
    if capacity-vitality<30:
        return 1
    if free_dates<=2 and items_at_level<12:
        return 1
    return 2
