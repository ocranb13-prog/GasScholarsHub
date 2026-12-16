import os

# Must run before `app` is imported. No real credentials are used or needed by these tests.
os.environ["ENV"] = "development"
os.environ["FIREBASE_PROJECT_ID"] = "gsh-test-project"
os.environ["ALLOWED_ORIGINS"] = "http://localhost:5500"
os.environ["GLOBAL_RATE_LIMIT_PER_MINUTE"] = "100000"  # don't trip the flood limiter during the test run
os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
