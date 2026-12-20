"""Per-user limits on the routes that cost the most to answer.

Each limit counts calls by user across all companies, in memory (one process; see
docs/DEPLOYMENT_TODO.md for the shared store a second process would need). Over the limit the
route answers 429 with `Retry-After`. A dependency written after the role check in a route's
signature runs after it, so a refused role is answered 403 and is not counted.

The numbers are well above what a person does by hand and well below what a script that loops
would do; the report export has its own limit (20 a minute) in `reports.py`.
"""

from typing import Annotated

from fastapi import Depends

from app.api.deps import throttle

IMPORT_UPLOADS_PER_MINUTE = 10
ATTACHMENT_UPLOADS_PER_MINUTE = 20
DETECTION_STARTS_PER_MINUTE = 5
FORECAST_RUNS_PER_MINUTE = 5
AUTO_MATCHES_PER_MINUTE = 10

ImportLimit = Annotated[None, Depends(throttle(IMPORT_UPLOADS_PER_MINUTE))]
AttachmentLimit = Annotated[None, Depends(throttle(ATTACHMENT_UPLOADS_PER_MINUTE))]
# one limit for both ways of starting a detection run (a run and a run that also trains)
DetectionLimit = Annotated[None, Depends(throttle(DETECTION_STARTS_PER_MINUTE))]
ForecastLimit = Annotated[None, Depends(throttle(FORECAST_RUNS_PER_MINUTE))]
AutoMatchLimit = Annotated[None, Depends(throttle(AUTO_MATCHES_PER_MINUTE))]
