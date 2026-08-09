import os

# Existing endpoint tests exercise domain contracts independently of browser
# authentication. Authentication behavior has dedicated service and middleware tests.
os.environ["JIUZHANG_AUTH_DISABLED"] = "true"
