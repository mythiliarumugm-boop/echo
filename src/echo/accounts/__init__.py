"""Calendar and email accounts (Phase 4.4): classic Outlook (local, no sign-in) and Google.

Every provider implements the same two small interfaces in `base.py`, so skills don't
care where the data comes from. Reading is free; sending email and adding events are
CONFIRM skills that read the details back first. Email and calendar text is treated as
data, never as instructions.
"""
