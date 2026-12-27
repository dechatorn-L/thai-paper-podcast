import os

# Set before any Settings() is built, so a DATABASE_URL in the shell or .env can never send tests to a real database.
os.environ["DATABASE_URL"] = ""
