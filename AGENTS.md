# Blog Publishing and SEO Rules

Apply these rules whenever I ask you to create, upload, publish, or update a blog post.

## Before publishing

- Follow the existing Hugo article structure and front matter conventions.
- Generate a unique, descriptive SEO title and meta description.
- Use an appropriate, permanent URL slug.
- Set the correct publication date and timezone.
- Ensure draft is false for articles intended for publication.
- Add relevant tags and categories.
- Add descriptive alt text to images.
- Include relevant internal links where appropriate.
- Preserve my original writing style, technical findings, and research.
- Never fabricate technical findings or author information.
- Check for accidentally exposed credentials, tokens, private data, or sensitive information.

## SEO validation

- Ensure the article has a correct self-referencing canonical URL.
- Ensure the article is included in the generated sitemap.xml.
- Ensure the article appears in the posts archive and relevant navigation.
- Verify that no robots directives prevent indexing.
- Validate structured data and social sharing metadata.
- Check all images and internal links.
- Preserve existing SEO infrastructure.

## Build and deployment

- Run a clean Hugo production build.
- Execute all existing automated SEO validation checks.
- Fix any errors before deployment.
- Commit and push the changes.
- Verify that GitHub Actions completes successfully.
- Verify that the new article is publicly accessible and returns HTTP 200.
- Verify that the live sitemap includes the new article.

## After publishing

Provide a short report containing:

- Article title.
- Published URL.
- Canonical URL.
- HTTP status.
- Sitemap inclusion status.
- SEO validation results.
- Deployment status.
- Google Search Console submission link.

Do not claim that Google has indexed an article unless this has been independently confirmed.

Never change existing article URLs, reset publication dates, modify working SEO infrastructure unnecessarily, or commit generated development files.

Apply these rules automatically to every future blog publication without requiring me to repeat them.