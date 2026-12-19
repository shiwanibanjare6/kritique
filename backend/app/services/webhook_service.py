import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import AsyncSessionLocal

from app.repositories.pull_request_repository import PullRequestRepository
from app.repositories.repository_repository import RepositoryRepository
from app.repositories.webhook_repository import WebhookRepository
from app.repositories.pull_request_file_repository import PullRequestFileRepository
from app.repositories.review_repository import ReviewRepository

from app.services.github_service import GitHubService
from app.services.ai_review_service import AIReviewService
from app.utils.ast_parser import describe_structure, is_python_file


logger = logging.getLogger(__name__)

# PR actions that change the code and need a new review.
# Other actions (closed, edited, labeled...) only update the stored PR details.
REVIEW_ACTIONS = {"opened", "synchronize", "reopened"}

class WebhookService:

    def __init__(self, db: AsyncSession):

        self.db = db

        self.repository_repo = RepositoryRepository(db)
        self.pull_request_repo = PullRequestRepository(db)
        self.pull_request_file_repo = PullRequestFileRepository(db)
        self.webhook_repo = WebhookRepository(db)
        self.review_repo = ReviewRepository(db)

        self.github_service = GitHubService()
        self.ai_review = AIReviewService()
         
    async def register_event(
        self,
        payload: dict,
        event_type: str,
        delivery_id: str,
    ) -> dict:
        """
        FAST step, runs before we reply to GitHub.

        Saves the webhook event and rejects duplicates. The slow AI review
        runs later in the background (see process_pull_request).
        """
        print("=" * 50)
        print("Webhook received")
        print(event_type)
        print(payload.get("action"))
        print("=" * 50)

        # Only real "pull_request" events. Other events such as
        # "pull_request_review" also carry a pull_request object, and our own
        # review comment would otherwise trigger another review.
        if event_type != "pull_request" or "pull_request" not in payload:
            return {
                "status": "ignored",
                "reason": "Not a pull_request event",
            }

        repo_data = payload["repository"]

        repository = await self.repository_repo.get_by_github_id(
            repo_data["id"]
        )

        if repository is None:

            repository = await self.repository_repo.create(
                github_id=repo_data["id"],
                owner=repo_data["owner"]["login"],
                name=repo_data["name"],
                full_name=repo_data["full_name"],
                default_branch=repo_data["default_branch"],
            )

        existing_event = await self.webhook_repo.get_by_delivery_id(
            delivery_id
        )

        if existing_event:
            print(f"Webhook {delivery_id} already processed.")
            return {
                "status": "duplicate",
                "delivery_id": delivery_id,
            }

        try:
            await self.webhook_repo.create(
                repository_id=repository.id,
                delivery_id=delivery_id,
                event_type=event_type,
                payload=payload,
            )
        except IntegrityError:
            # Two copies of the same delivery arrived at the same moment:
            # both passed the check above, but the UNIQUE constraint on
            # delivery_id lets only one insert succeed.
            await self.db.rollback()
            return {
                "status": "duplicate",
                "delivery_id": delivery_id,
            }

        return {
            "status": "accepted",
            "delivery_id": delivery_id,
            "action": payload.get("action"),
        }

    async def process_pull_request(
        self,
        payload: dict,
    ):
        """
        SLOW step, runs in the background after GitHub already got its reply:
        fetch the changed files, run the AI + AST review, save it and post it
        back on the PR.
        """
        repository = await self.repository_repo.get_by_github_id(
            payload["repository"]["id"]
        )

        pr = payload["pull_request"]
        action = payload.get("action")
        head_sha = pr["head"]["sha"]
        print("Pull Request Found")

        existing_pr = await self.pull_request_repo.get_by_github_id(
            pr["id"]
        )

        if existing_pr is None:

            saved_pr = await self.pull_request_repo.create(
                repository_id=repository.id,
                github_pr_id=pr["id"],
                html_url=pr["html_url"],
                pr_number=pr["number"],
                title=pr["title"],
                author=pr["user"]["login"],
                state=pr["state"],
                base_branch=pr["base"]["ref"],
                head_branch=pr["head"]["ref"],
            )

        else:

            # Track PR updates: keep the stored details in sync with GitHub.
            existing_pr.title = pr["title"]
            existing_pr.state = pr["state"]
            existing_pr.base_branch = pr["base"]["ref"]
            existing_pr.head_branch = pr["head"]["ref"]
            await self.db.commit()

            saved_pr = existing_pr

        if action not in REVIEW_ACTIONS:
            return {
                "status": "tracked",
                "action": action,
                "pull_request": saved_pr.pr_number,
            }

        files = await self.github_service.get_pull_request_files(
            repository.owner,
            repository.name,
            saved_pr.pr_number,
        )
        

        await self.pull_request_file_repo.delete_by_pr(
            saved_pr.id
        )

        overall_summary = []
        pr_summaries = []

        # Collect each file's scores; an agent that failed (or a skipped
        # binary file) gives None, which is left out of the averages.
        review_scores = {
            "security_score": [],
            "style_score": [],
            "architecture_score": [],
            "final_score": [],
        }

        all_comments = []

        all_agent_output = []

        structure_lines = []

        cache_hits = 0
        for file in files:

            # Save PR file
            await self.pull_request_file_repo.create(
                pull_request_id=saved_pr.id,
                filename=file["filename"],
                status=file["status"],
                additions=file["additions"],
                deletions=file["deletions"],
                changes=file["changes"],
                patch=file.get("patch"),
            )

            # For Python files, fetch the full new file so it can be
            # parsed into an AST (a diff alone is not valid Python).
            source = None

            if (
                is_python_file(file["filename"])
                and file["status"] != "removed"
                and file.get("patch")
            ):
                source = await self.github_service.get_file_content(
                    repository.owner,
                    repository.name,
                    file["filename"],
                    head_sha,
                )

            # AI Review (served from Redis if this exact diff was reviewed before)
            print(file["filename"])
            review = await self.ai_review.review_code(
                filename=file["filename"],
                patch=file.get("patch"),
                source=source,
            )

            if review.get("cached"):
                cache_hits += 1

            structure_text = describe_structure(review.get("structure"))

            if structure_text:
                structure_lines.append(f"- `{file['filename']}`: {structure_text}")

            all_agent_output.append(
                {
                    "file": file["filename"],
                    "review": review,
                }
            )

            overall_summary.append(
    f"""
## 📄 {file['filename']}

### Summary
{review['summary']}

### Overall Recommendation
{review.get("merge_recommendation", "Merge After Minor Changes")}

### Security
{review.get("security_reason", "No security issues detected.")}

### Style
{review.get("style_reason", "Code style is acceptable.")}

### Architecture
{review.get("architecture_reason", "Architecture looks good.")}

### Code Structure (AST)
{structure_text or "Not analyzed (not a Python file)."}
"""
)
            
            pr_summaries.append(
    f"""
File: {file['filename']}

Summary:
{review['summary']}

Security Score: {review['security_score']}
Style Score: {review['style_score']}
Architecture Score: {review['architecture_score']}
Overall Score: {review['final_score']}

Code Structure (AST): {structure_text or "n/a"}
"""
)

            for key in review_scores:
                if review.get(key) is not None:
                    review_scores[key].append(review[key])

            for comment in review.get("comments", []):

                github_comment = {
                    "path": file["filename"],
                    "line": comment["line"],
                    "side": "RIGHT",
                    "body": (
                        f"**{comment['severity'].upper()}**\n\n"
                        f"{comment['comment']}"
                    ),
                }

                all_comments.append(github_comment)
        overall_review = await self.ai_review.review_pull_request(
            pr_summaries
        )
        
        summary = "\n\n".join(overall_summary)

        def average(values: list) -> float:
            return sum(values) / len(values) if values else 0.0

        security_score = average(review_scores["security_score"])
        style_score = average(review_scores["style_score"])
        architecture_score = average(review_scores["architecture_score"])
        final_score = average(review_scores["final_score"])

        await self.review_repo.create(
    pull_request_id=saved_pr.id,

    summary=overall_review["summary"],

    security_score=security_score,
    style_score=style_score,
    architecture_score=architecture_score,
    final_score=final_score,

    merge_recommendation=overall_review["merge_recommendation"],
    risk_level=overall_review["risk_level"],
    strengths=overall_review["strengths"],
    weaknesses=overall_review["weaknesses"],

    agent_output=all_agent_output,
)

        print("\n" + "=" * 80)
        print("AI REVIEW")
        print("=" * 80)
        print(summary)
        print("=" * 80)

        await self.github_service.create_review(
    owner=repository.owner,
    repo=repository.name,
    pull_number=saved_pr.pr_number,
    body=(
        f"## 🤖 AI Review Summary\n\n"
        f"{overall_review['summary']}\n\n"
        f"### Risk Level\n"
        f"{overall_review['risk_level']}\n\n"
        f"### Merge Recommendation\n"
        f"{overall_review['merge_recommendation']}\n\n"
        f"### Strengths\n"
        + "\n".join(f"- {s}" for s in overall_review["strengths"])
        + "\n\n### Weaknesses\n"
        + "\n".join(f"- {w}" for w in overall_review["weaknesses"])
        + (
            "\n\n### Code Structure (AST)\n" + "\n".join(structure_lines)
            if structure_lines
            else ""
        )
    ),
    comments=all_comments if all_comments else None,
)

        return {
            "status": "saved",
            "repository": repository.full_name,
            "pull_request": saved_pr.pr_number,
            "files_processed": len(files),
            "cache_hits": cache_hits,
            "overall_score": round(final_score, 2),
        }


async def process_pull_request_in_background(payload: dict) -> None:
    """
    Runs after the webhook response is sent.

    It opens its OWN database session, because the request's session is
    closed as soon as the response goes back to GitHub.
    """
    async with AsyncSessionLocal() as db:
        try:
            result = await WebhookService(db).process_pull_request(payload)
            logger.info("Background review finished: %s", result)
        except Exception:
            # The reply to GitHub is already sent, so log the error instead
            # of crashing; the event is still saved in webhook_events.
            logger.exception("Background review failed")
