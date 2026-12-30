"""Planning — the thirteenth bounded context (KAN-804, ADR on Decision A of
Aftersales slice 1, amending ADR-131): resources (people, workplaces,
bookable cars) with their types and qualifications; bookings
and blocks; the overlap rule; the record of an overruled warning.

It sits above `platform` and `worktime` and below `integration`, and calls
nothing above itself: `platform`, and of `worktime` only the names of its
facts (the consumers) and one read (the reconciliation), never in a request.
An order, a car or a customer is known here only as an id with the label the
caller passes in (the three-column pattern). A person's working hours are
worktime's, and so are breaks and absences; planning reads its own copies of
them (ADR-522, KAN-1872, KAN-1874).
"""
