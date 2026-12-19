from urllib.parse import quote

import httpx

from app.core.config import settings


class GitHubClient:

    def __init__(self):
        self.base_url = "https://api.github.com"

        self.headers = {
            "Authorization": f"Bearer {settings.GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
        }

    async def get_file_content(
        self,
        owner: str,
        repo: str,
        path: str,
        ref: str,
    ) -> str | None:
        """
        Full text of one file at a given commit (used for AST analysis).

        `ref` is the PR's head commit SHA, so we read the NEW version of the
        file. Returns None if the file cannot be read (deleted, too big, etc.).
        """
        url = f"{self.base_url}/repos/{owner}/{repo}/contents/{quote(path)}"

        headers = {
            **self.headers,
            "Accept": "application/vnd.github.raw+json",
        }

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    url,
                    headers=headers,
                    params={"ref": ref},
                )

            response.raise_for_status()
            return response.text

        except httpx.HTTPError:
            return None

    async def get_pull_request(
        self,
        owner: str,
        repo: str,
        number: int,
    ):
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{number}"

        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                headers=self.headers,
            )

        response.raise_for_status()
        return response.json()

    async def get_pull_request_files(
        self,
        owner: str,
        repo: str,
        number: int,
    ):
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{number}/files"

        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                headers=self.headers,
            )

        response.raise_for_status()
        return response.json()

    async def create_pull_request_review(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        body: str,
        comments: list | None = None,
    ):
        """
        Creates an overall review.
        If comments are supplied, GitHub will create inline review comments.
        """

        url = (
            f"{self.base_url}/repos/"
            f"{owner}/{repo}/pulls/{pull_number}/reviews"
        )

        payload = {
            "body": body,
            "event": "COMMENT",
        }

        if comments:
            payload["comments"] = comments

        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                headers=self.headers,
                json=payload,
            )
            
            
        async def get_repositories(self):
            url = f"{self.base_url}/user/repos"

        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                headers=self.headers,
                params={
                    "per_page": 100,
                    "sort": "updated",
                },
            )

        response.raise_for_status()
        return response.json()
    
    
        async def get_repositories(self):
            url = f"{self.base_url}/user/repos"

        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                headers=self.headers,
                params={
                    "per_page": 100,
                },
            )
            
    async def get_repositories(self):
        url = f"{self.base_url}/user/repos"

        async with httpx.AsyncClient() as client:
            response = await client.get(
                url,
                headers=self.headers,
                params={
                    "per_page": 100,
                },
            )

        response.raise_for_status()
        return response.json()
    
    
    