"""Calendar days as plain datetime bounds.

Django's ``created_at__date`` lookups make MySQL convert time zones with
CONVERT_TZ, which returns NULL when the server's time zone tables are not
loaded. Every row then drops out of the filter without any error. Comparing the
column with aware datetimes does the conversion in Python instead.

    created_at__date__gte=day  ->  created_at__gte=day_start(day)
    created_at__date__lte=day  ->  created_at__lte=day_end(day)
    created_at__date__lt=day   ->  created_at__lt=day_start(day)
"""

from datetime import datetime, time

from django.db.models import DateField
from django.utils import timezone


def _bound(day, clock):
    # Accepts a date or a "YYYY-MM-DD" query parameter; a bad string raises the
    # same ValidationError the __date lookup did.
    day = DateField().to_python(day)
    return timezone.make_aware(datetime.combine(day, clock))


def day_start(day):
    """First instant of ``day`` in the project's time zone."""
    return _bound(day, time.min)


def day_end(day):
    """Last instant of ``day`` in the project's time zone."""
    return _bound(day, time.max)
