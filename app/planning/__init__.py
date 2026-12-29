"""Planning — the thirteenth bounded context (KAN-804, ADR on Decision A of
Aftersales slice 1, amending ADR-131): resources (people, workplaces,
bookable cars) with their types and qualifications; bookings
and blocks; the overlap rule; the record of an overruled warning.

It sits above `platform` and `worktime` and below `integration`, and calls
nothing above itself: `platform`, and of `worktime` only the name of its
fact (the consumer) and one read (the reconciliation), never in a request.
An order, a car or a customer is known here only as an id with the label the
caller passes in (the three-column pattern). A person's working hours are
worktime's; planning reads its own copy of them (ADR-522, KAN-1872).
"""
