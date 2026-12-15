"""Phase 8 skills: match resumes to a job, and the job list. Nothing is ever submitted."""

from __future__ import annotations

from echo.resumes.drafts import DraftWriter
from echo.resumes.jobs import STATUSES, JobList
from echo.resumes.match import CONSENT, ResumeMatcher
from echo.skills.base import Risk, Skill, SkillRegistry


def register_resume_skills(registry: SkillRegistry, matcher: ResumeMatcher,
                           jobs: JobList, drafts: DraftWriter | None = None) -> SkillRegistry:
    def consent_first(args: dict) -> tuple[Risk, str]:
        # The first time, resume text leaving the PC needs a yes; after that, no question.
        return (Risk.SAFE, "") if matcher.consented else (Risk.CONFIRM, "")

    registry.register(Skill(
        "match_resumes_to_job",
        "Compare the user's resumes (from their resumes folder) with the job post they "
        "copied to the clipboard (text or link): a score per resume, matching and missing "
        "skills, and a tip. Use for 'how well do my resumes fit this job?', 'which resume "
        "should I use for this job?'. It never applies to anything.",
        lambda: matcher.match(),
        risk=Risk.SAFE, confirm_question=lambda args: CONSENT, risk_for=consent_first,
        final_reply=True))

    if drafts is not None:
        registry.register(Skill(
            "write_application_drafts",
            "Write a tailored resume draft and a cover letter draft (Word files) for the job "
            "post on the clipboard, or the job compared last, for the user to review. Use for "
            "'tailor my resume for this job', 'write a cover letter for this job'. It never "
            "sends or submits anything.",
            lambda resume=None: drafts.write_drafts(resume),
            {"type": "object",
             "properties": {"resume": {"type": ["string", "null"],
                                       "description": "which resume, only if the user named "
                                                      "one"}}},
            risk=Risk.SAFE, confirm_question=lambda args: CONSENT, risk_for=consent_first,
            final_reply=True))

    def set_status(company: str, status: str) -> str:
        try:
            return jobs.set_status(company, status)
        except ValueError as exc:
            return f"Not done: {exc}."

    registry.register(Skill(
        "list_jobs", "Read the user's job list: jobs they checked, status and best score.",
        lambda: jobs.describe(), read_only=True))
    registry.register(Skill(
        "update_job_status",
        "Change a job's status on the user's job list, e.g. after THEY applied. Echo never "
        "applies itself.",
        set_status,
        {"type": "object",
         "properties": {"company": {"type": "string", "description": "company or job title"},
                        "status": {"type": "string", "enum": list(STATUSES)}},
         "required": ["company", "status"]}))
    return registry
