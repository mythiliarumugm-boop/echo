"""File access (Phase 3): list, find, read and act on files - only inside allowed folders.

Every file operation goes through `FileAccess`, which enforces:
  * allowed roots only (from [files].allowed_folders) - never the whole drive;
  * excluded folders (the Echo project, .venv, .git, AppData, ...);
  * sensitive files (visa, transcripts, medical, finance, resumes, ...) are hidden,
    never read, never indexed - detected by file name and by content.
"""
