# atlassian-dc tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

98 tools in the historical schema snapshot.

### jira_get_user_profile

Retrieve profile information for a specific Jira user.

Verification: Actual own-user lookup passed in run `34810934608`; not a test of other users or Jira write operations.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `user_identifier` | yes | string |

### jira_search_assignable_users

Search Jira users assignable in a given project or issue.  Use this when you have a display name / partial name / email fragment and need a concrete identifier (``name`` / ``key`` for Server/DC, ``accountId`` for Cloud) to feed into assignee, reporter, watcher, etc.  Returns the full result set so the caller can disambiguate when several users match — ``get_user_profile`` only resolves one identifier and is not designed for human-name search.  Exactly one of ``project_key`` or ``issue_key`` must be provided — the underlying API (``/user/assignable/search``) requires a project or issue context and works without the global "Browse Users" permission that bot accounts in locked-down DC instances often lack.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `query` | yes | string |
| `project_key` | no | string |
| `issue_key` | no | string |
| `limit` | no | integer |

### jira_get_issue_watchers

Get the list of watchers for a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_add_watcher

Add a user as a watcher to a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `user_identifier` | yes | string |

### jira_remove_watcher

Remove a user from watching a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `username` | no | string |
| `account_id` | no | string |

### jira_get_issue

Get details of a specific Jira issue.  Includes Epic links and relationship information. Use the ``include`` parameter to inline enrichments (remote_links, transitions, watchers, changelog, comments, worklogs) so that separate tool calls are not needed.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `fields` | no | string |
| `expand` | no | string |
| `comment_limit` | no | integer |
| `properties` | no | string |
| `update_history` | no | boolean |
| `include` | no | string |
| `use_display_names` | no | boolean |

### jira_search

Search Jira issues using JQL (Jira Query Language).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `jql` | yes | string |
| `fields` | no | string |
| `limit` | no | integer |
| `start_at` | no | integer |
| `projects_filter` | no | string |
| `expand` | no | string |
| `page_token` | no | string |
| `use_display_names` | no | boolean |

### jira_search_fields

Search Jira fields by keyword with fuzzy match.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `keyword` | no | string |
| `limit` | no | integer |
| `refresh` | no | boolean |

### jira_get_field_options

Get allowed option values for a custom field.  Returns the list of valid options for select, multi-select, radio, checkbox, and cascading select custom fields.  Cloud: Uses the Field Context Option API. If context_id is not provided, automatically resolves to the global context.  Server/DC: Uses createmeta to get allowedValues. Requires project_key and issue_type parameters.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `field_id` | yes | string |
| `context_id` | no | string |
| `project_key` | no | string |
| `issue_type` | no | string |
| `contains` | no | string |
| `return_limit` | no | integer |
| `values_only` | no | boolean |

### jira_get_project_issues

Get all issues for a specific Jira project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `limit` | no | integer |
| `start_at` | no | integer |

### jira_get_transitions

Get available status transitions for a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_get_worklog

Get worklog entries for a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_download_attachments

Download attachments from a Jira issue.  Returns attachment contents as base64-encoded content so that they are available over the MCP protocol without requiring filesystem access on the server. Image attachments are returned as ``EmbeddedResource`` blobs; all other attachments (documents, archives, etc.) are returned as ``TextContent`` carrying a base64 payload, since many MCP clients only forward ``EmbeddedResource`` blobs for recognized image MIME types and otherwise drop the attachment (#1419).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_get_issue_images

Get all images attached to a Jira issue as inline image content.  Filters attachments to images only (PNG, JPEG, GIF, WebP, SVG, BMP) and returns them as base64-encoded ImageContent that clients can render directly. Non-image attachments are excluded.  Files with ambiguous MIME types (application/octet-stream) are detected by filename extension as a fallback. Images larger than 50 MB are skipped with an error entry in the summary.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_get_agile_boards

Get jira agile boards by name, project key, or type.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `board_name` | no | string |
| `project_key` | no | string |
| `board_type` | no | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_board_issues

Get all issues linked to a specific board filtered by JQL.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `board_id` | yes | string |
| `jql` | yes | string |
| `fields` | no | string |
| `start_at` | no | integer |
| `limit` | no | integer |
| `expand` | no | string |

### jira_get_sprints_from_board

Get jira sprints from board by state.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `board_id` | yes | string |
| `state` | no | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_sprint_issues

Get jira issues from sprint.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `sprint_id` | yes | string |
| `fields` | no | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_link_types

Get all available issue link types.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `name_filter` | no | string |

### jira_create_issue

Create a new Jira issue with optional Epic link or parent for subtasks.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `summary` | yes | string |
| `issue_type` | yes | string |
| `assignee` | no | string |
| `description` | no | string |
| `components` | no | string |
| `additional_fields` | no | string |

### jira_batch_create_issues

Create multiple Jira issues in a batch.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issues` | yes | string |
| `validate_only` | no | boolean |

### jira_batch_get_changelogs

Get changelogs for multiple Jira issues (Cloud only).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_ids_or_keys` | yes | string |
| `fields` | no | string |
| `limit` | no | integer |

### jira_update_issue

Update an existing Jira issue including changing status, adding Epic links, updating fields, etc.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `fields` | yes | string |
| `additional_fields` | no | string |
| `components` | no | string |
| `attachments` | no | string |
| `return_fields` | no | string |

### jira_assign_issue

Assign a Jira issue to a user using the dedicated assignment endpoint.  This is more reliable than setting assignee via update_issue, which is silently ignored by some Jira configurations. Uses PUT /issue/{key}/assignee.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `assignee` | no | string |

### jira_delete_issue

Delete an existing Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_move_issue

Move a Jira issue to a different project (Jira Cloud only).  Uses Jira Cloud's bulk move API to perform a cross-project move. The issue keeps its current issue type and may be assigned a new key in the target project (e.g., OLDPROJ-123 becomes NEWPROJ-456).  The move is processed asynchronously on Jira's side; this tool polls until confirmed or times out after 30 seconds.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `target_project_key` | yes | string |

### jira_add_comment

Add a comment to a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `body` | yes | string |
| `visibility` | no | string |
| `public` | no | boolean |

### jira_edit_comment

Edit an existing comment on a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `comment_id` | yes | string |
| `body` | yes | string |
| `visibility` | no | string |

### jira_add_worklog

Add a worklog entry to a Jira issue.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `time_spent` | yes | string |
| `comment` | no | string |
| `started` | no | string |
| `original_estimate` | no | string |
| `remaining_estimate` | no | string |

### jira_link_to_epic

Link an existing issue to an epic.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `epic_key` | yes | string |

### jira_create_issue_link

Create a link between two Jira issues.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `link_type` | yes | string |
| `inward_issue_key` | yes | string |
| `outward_issue_key` | yes | string |
| `comment` | no | string |
| `comment_visibility` | no | string |

### jira_create_remote_issue_link

Create a remote issue link (web link or Confluence link) for a Jira issue.  This tool allows you to add web links and Confluence links to Jira issues. The links will appear in the issue's "Links" section and can be clicked to navigate to external resources.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `url` | yes | string |
| `title` | yes | string |
| `summary` | no | string |
| `relationship` | no | string |
| `icon_url` | no | string |

### jira_remove_issue_link

Remove a link between two Jira issues.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `link_id` | yes | string |

### jira_transition_issue

Transition a Jira issue to a new status.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `transition_id` | yes | string |
| `fields` | no | string |
| `comment` | no | string |

### jira_create_sprint

Create Jira sprint for a board.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `board_id` | yes | string |
| `name` | yes | string |
| `start_date` | yes | string |
| `end_date` | yes | string |
| `goal` | no | string |

### jira_update_sprint

Update jira sprint.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `sprint_id` | yes | string |
| `name` | no | string |
| `state` | no | string |
| `start_date` | no | string |
| `end_date` | no | string |
| `goal` | no | string |

### jira_add_issues_to_sprint

Add issues to a Jira sprint.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `sprint_id` | yes | string |
| `issue_keys` | yes | string |

### jira_move_issues_to_backlog

Move issues to the backlog, removing them from any sprint.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_keys` | yes | string |

### jira_get_project_issue_types

Get available issue types for a Jira project.  Returns the list of issue types (Bug, Task, Story, Epic, etc.) that can be created in the specified project. Use the returned issue type IDs with get_create_fields to discover what fields each type requires.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |

### jira_get_create_fields

Get fields available for creating an issue of a specific type.  Returns all fields (required and optional) for the given project and issue type, including field names, IDs, whether they're required, and their schema. Use jira_get_field_options when a returned field needs its allowed values.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `issue_type_id` | yes | string |

### jira_get_project_versions

Get all fix versions for a specific Jira project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |

### jira_get_project_components

Get all components for a specific Jira project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |

### jira_get_all_projects

Get all Jira projects accessible to the current user.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `include_archived` | no | boolean |

### jira_search_projects

Search for Jira projects by name or key prefix.  Uses the projects picker endpoint to return a ranked list of matching projects without fetching every visible project on the instance.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `query` | yes | string |
| `max_results` | no | integer |
| `current_project_ids` | no | string |

### jira_get_project_fields

Get the fields available on issues of a project (the create schema), deduplicated across the project's issue types — i.e. which fields tickets in this project have, regardless of whether they are filled.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |

### jira_get_service_desk_for_project

Get the Jira Service Desk associated with a project key.  Server/Data Center only. Not available on Jira Cloud.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |

### jira_get_service_desk_queues

Get queues for a Jira Service Desk.  Server/Data Center only. Not available on Jira Cloud.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `service_desk_id` | yes | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_queue_issues

Get issues from a Jira Service Desk queue.  Server/Data Center only. Not available on Jira Cloud.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `service_desk_id` | yes | string |
| `queue_id` | yes | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_request_types

Get request types for a Jira Service Management service desk.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `service_desk_id` | yes | string |
| `start_at` | no | integer |
| `limit` | no | integer |

### jira_get_request_type_fields

Get field definitions for a Jira Service Management request type.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `service_desk_id` | yes | string |
| `request_type_id` | yes | string |

### jira_create_customer_request

Create a Jira Service Management customer request.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `service_desk_id` | yes | string |
| `request_type_id` | yes | string |
| `request_field_values` | yes | string |
| `raise_on_behalf_of` | no | string |
| `request_participants` | no | string |
| `attachments` | no | string |
| `strict_on_behalf` | no | boolean |

### jira_create_version

Create a new fix version in a Jira project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `name` | yes | string |
| `start_date` | no | string |
| `release_date` | no | string |
| `description` | no | string |

### jira_batch_create_versions

Batch create multiple versions in a Jira project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `versions` | yes | string |

### jira_update_version

Update an existing fix version in a Jira project.  Only fields explicitly provided are modified; other attributes of the version are left untouched. Useful for archiving/unarchiving versions, renaming, or shifting release dates without recreating them.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `version_id` | yes | string |
| `name` | no | string |
| `description` | no | string |
| `start_date` | no | string |
| `release_date` | no | string |
| `archived` | no | boolean |
| `released` | no | boolean |

### jira_get_issue_proforma_forms

Get all ProForma forms associated with a Jira issue.  Uses the new Jira Forms REST API. Form IDs are returned as UUIDs.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |

### jira_get_proforma_form_details

Get detailed information about a specific ProForma form.  Uses the new Jira Forms REST API. Returns form details including ADF design structure.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `form_id` | yes | string |

### jira_update_proforma_form_answers

Update form field answers using the Jira Forms REST API.  This is the primary method for updating form data. Each answer object must specify the question ID, answer type, and value.  **⚠️ KNOWN LIMITATION - DATETIME fields:** The Jira Forms API does NOT properly preserve time components in DATETIME fields. Only the date portion is stored; times are reset to midnight (00:00:00).  **Workaround for DATETIME fields:** Use jira_update_issue to directly update the underlying custom fields instead: 1. Get the custom field ID from the form details (question's "jiraField" property) 2. Use jira_update_issue with fields like: {"customfield_XXXXX": "2026-01-09T11:50:00-08:00"}  Example: ```python # Instead of updating via form (loses time): # jira_update_proforma_form_answers(issue_key, form_id, [{"questionId": "91", "type": "DATETIME", "value": "..."}])  # Use direct field update (preserves time): jira_update_issue(issue_key, {"customfield_10542": "2026-01-09T11:50:00-08:00"}) ```  **Automatic DateTime Conversion:** For DATE and DATETIME fields, you can provide values as: - ISO 8601 strings (e.g., "2024-12-17T19:00:00Z", "2024-12-17") - Unix timestamps in milliseconds (e.g., 1734465600000)  The tool automatically converts ISO 8601 strings to Unix timestamps.  Example answers: [     {"questionId": "q1", "type": "TEXT", "value": "Updated description"},     {"questionId": "q2", "type": "SELECT", "value": "Product A"},     {"questionId": "q3", "type": "NUMBER", "value": 42},     {"questionId": "q4", "type": "DATE", "value": "2024-12-17"} ]  Common answer types: - TEXT: String values - NUMBER: Numeric values - DATE: Date values (ISO 8601 string or Unix timestamp in ms) - DATETIME: DateTime values - ⚠️ USE WORKAROUND ABOVE - SELECT: Single selection from options - MULTI_SELECT: Multiple selections (value as list) - CHECKBOX: Boolean values

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `form_id` | yes | string |
| `answers` | yes | array |

### jira_get_issue_dates

Get date information and status transition history for a Jira issue.  Returns dates (created, updated, due date, resolution date) and optionally status change history with time tracking for workflow analysis.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `include_status_changes` | no | boolean |
| `include_status_summary` | no | boolean |

### jira_get_issue_sla

Calculate SLA metrics for a Jira issue.  Computes various time-based metrics including cycle time, lead time, time spent in each status, due date compliance, and more.  Working hours can be configured via environment variables: - JIRA_SLA_WORKING_HOURS_ONLY: Enable working hours filtering (true/false) - JIRA_SLA_WORKING_HOURS_START: Start time (e.g., "09:00") - JIRA_SLA_WORKING_HOURS_END: End time (e.g., "17:00") - JIRA_SLA_WORKING_DAYS: Working days (e.g., "1,2,3,4,5" for Mon-Fri) - JIRA_SLA_TIMEZONE: Timezone for calculations (e.g., "America/New_York")

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `metrics` | no | string |
| `working_hours_only` | no | boolean |
| `include_raw_dates` | no | boolean |

### jira_get_issue_development_info

Get development information (PRs, commits, branches) linked to a Jira issue.  This retrieves the development panel information that shows linked pull requests, branches, and commits from connected source control systems like Bitbucket, GitHub, or GitLab.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_key` | yes | string |
| `application_type` | no | string |
| `data_type` | no | string |

### jira_get_issues_development_info

Get development information for multiple Jira issues.  Batch retrieves development panel information (PRs, commits, branches) for multiple issues at once.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `issue_keys` | yes | string |
| `application_type` | no | string |
| `data_type` | no | string |

### jira_get_project_epic_hierarchy

Group a project's epics under their cross-project parent issues.  Fetches all epics in the project, detects their parent issue via the parent field or inward issue links, then groups them by parent. Epics with no detected parent appear under "Unlinked". Useful for understanding how a project's epics roll up to initiatives in another project.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `max_epics` | no | integer |

### jira_get_cross_project_dependencies

Find all cross-project issue links for a project.  Scans issues in the project, extracts every issue link whose target belongs to a different project, and groups them by target project and link type. Useful for dependency analysis across multi-project Jira setups.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `project_key` | yes | string |
| `max_issues` | no | integer |

### confluence_search

Search Confluence content using simple terms or CQL.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `query` | yes | string |
| `limit` | no | integer |
| `spaces_filter` | no | string |

### confluence_get_page

Get content of a specific Confluence page by its ID, or by its title and space key.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | no | string |
| `title` | no | string |
| `space_key` | no | string |
| `include_metadata` | no | boolean |
| `convert_to_markdown` | no | boolean |

### confluence_get_page_children

Get child pages and folders of a specific Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `parent_id` | yes | string |
| `expand` | no | string |
| `limit` | no | integer |
| `include_content` | no | boolean |
| `convert_to_markdown` | no | boolean |
| `start` | no | integer |
| `include_folders` | no | boolean |

### confluence_get_space_page_tree

Get page hierarchy for a Confluence space as a flat list.  Returns pages with parent_id and depth attributes for token-efficient processing. Filter by depth to focus on relevant sections, or find pages by title. Much more efficient than rendering full ASCII trees.  Use this to understand space organization before creating/moving pages.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `space_key` | yes | string |
| `limit` | no | integer |

### confluence_get_comments

Get comments for a specific Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |

### confluence_get_labels

Get labels for Confluence content (pages, blog posts, or attachments).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |

### confluence_add_label

Add label to Confluence content (pages, blog posts, or attachments).  Useful for: - Categorizing attachments (e.g., 'screenshot', 'diagram', 'legal-doc') - Tracking status (e.g., 'approved', 'needs-review', 'archived') - Filtering content by topic or version

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `name` | yes | string |

### confluence_create_page

Create a new Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `space_key` | yes | string |
| `title` | yes | string |
| `content` | no | string |
| `parent_id` | no | string |
| `content_format` | no | string |
| `enable_heading_anchors` | no | boolean |
| `include_content` | no | boolean |
| `emoji` | no | string |
| `content_file` | no | string |
| `page_width` | no | string |
| `table_layout` | no | string |
| `subtype` | no | string |

### confluence_update_page

Update an existing Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `title` | yes | string |
| `content` | no | string |
| `is_minor_edit` | no | boolean |
| `version_comment` | no | string |
| `parent_id` | no | string |
| `content_format` | no | string |
| `enable_heading_anchors` | no | boolean |
| `include_content` | no | boolean |
| `emoji` | no | string |
| `content_file` | no | string |
| `page_width` | no | string |
| `table_layout` | no | string |

### confluence_update_page_section

Update a single section of a Confluence page without affecting the rest.  Replaces only the content beneath a named heading, leaving all other sections, macros, layouts, and Confluence-specific elements completely intact. This avoids the data loss that occurs when a full page is downloaded as Markdown, edited, and re-uploaded.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `heading_text` | yes | string |
| `new_content` | yes | string |
| `content_format` | no | string |
| `is_minor_edit` | no | boolean |
| `version_comment` | no | string |

### confluence_delete_page

Delete an existing Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |

### confluence_move_page

Move a Confluence page to a new parent or space.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `target_parent_id` | no | string |
| `target_space_key` | no | string |
| `position` | no | string |

### confluence_add_comment

Add a comment to a Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `body` | yes | string |

### confluence_reply_to_comment

Reply to an existing comment thread on a Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `comment_id` | yes | string |
| `body` | yes | string |

### confluence_get_inline_comments

Get all inline comments for a Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |

### confluence_add_inline_comment

Add an inline comment anchored to a text selection on a page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `body` | yes | string |
| `text_selection` | yes | string |
| `text_selection_match_count` | no | integer |
| `text_selection_match_index` | no | integer |

### confluence_search_user

Search Confluence users using CQL (Cloud) or group member API (Server/DC).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `query` | yes | string |
| `limit` | no | integer |
| `group_name` | no | string |

### confluence_get_page_history

Get a historical version of a specific Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `version` | yes | integer |
| `convert_to_markdown` | no | boolean |

### confluence_get_page_diff

Get a unified diff between two versions of a Confluence page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `from_version` | yes | integer |
| `to_version` | yes | integer |

### confluence_get_page_views

Get view statistics for a Confluence page.  Note: This tool is only available for Confluence Cloud. Server/Data Center instances do not support the Analytics API.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `include_title` | no | boolean |

### confluence_upload_attachment

Upload an attachment to Confluence content (page or blog post).  Provide the file either as a server-readable path ('file_path') or as base64-encoded content ('content_base64' together with 'filename'). The base64 form is intended for remote or containerized servers that cannot read host file paths. Exactly one of the two must be supplied.  If the attachment already exists (same filename), a new version is created. This is useful for: - Attaching documents, images, or files to a page - Updating existing attachments with new versions - Adding supporting materials to documentation

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |
| `file_path` | no | string |
| `content_base64` | no | string |
| `filename` | no | string |
| `comment` | no | string |
| `minor_edit` | no | boolean |

### confluence_upload_attachments

Upload multiple attachments to Confluence content in a single operation.  More efficient than calling upload_attachment multiple times. If files with the same names exist, new versions are created automatically.  Useful for: - Bulk uploading documentation assets (diagrams, screenshots, etc.) - Adding multiple related files to a page at once - Batch updating existing attachments with new versions

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |
| `file_paths` | yes | string |
| `comment` | no | string |
| `minor_edit` | no | boolean |

### confluence_get_attachments

List all attachments for a Confluence content item (page or blog post).  Returns metadata about attachments including: - Attachment ID, title, and file type - File size and download URL - Creation/modification dates - Version information  **Important**: Confluence API returns 'application/octet-stream' as the media type for most binary files (PNG, JPG, PDF) instead of specific types like 'image/png'. For filtering by file type, using the 'filename' parameter is more reliable (e.g., filename='*.png' pattern matching if supported, or exact filename).  Useful for: - Discovering what files are attached to a page - Getting attachment IDs for download operations - Checking if a specific file exists - Listing images/documents for processing

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |
| `start` | no | integer |
| `limit` | no | integer |
| `filename` | no | string |
| `media_type` | no | string |

### confluence_download_attachment

Download an attachment from Confluence as an embedded resource.  Returns the attachment content as a base64-encoded embedded resource so that it is available over the MCP protocol without requiring filesystem access on the server. Files larger than 50 MB are not downloaded inline; a descriptive error message is returned instead.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `attachment_id` | yes | string |

### confluence_download_content_attachments

Download all attachments for a Confluence content item as embedded resources.  Returns attachment contents as base64-encoded embedded resources so that they are available over the MCP protocol without requiring filesystem access on the server. Files larger than 50 MB are skipped with an error entry in the summary.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |

### confluence_delete_attachment

Permanently delete an attachment from Confluence.  **Warning**: This action cannot be undone! The attachment and ALL its versions will be permanently deleted.  Use this tool to: - Remove outdated or incorrect attachments - Clean up duplicate files - Delete sensitive information that was accidentally uploaded  Best practices: - Verify the attachment ID before deletion using get_attachments - Consider downloading the attachment first as a backup - Check with content owners before deleting shared attachments

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `attachment_id` | yes | string |

### confluence_get_page_images

Get all images attached to a Confluence page as inline image content.  Filters attachments to images only (PNG, JPEG, GIF, WebP, SVG, BMP) and returns them as base64-encoded ImageContent that clients can render directly. Non-image attachments are excluded.  Files with ambiguous MIME types (application/octet-stream) are detected by filename extension as a fallback. Images larger than 50 MB are skipped with an error entry in the summary.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |

### confluence_list_page_templates

List Confluence page content templates.  This operation is only available for Confluence Cloud. Returns template metadata (ID, name, description, type) without the full body.  Use confluence_get_page_template to fetch a template's body.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `space_key` | no | string |
| `limit` | no | integer |

### confluence_get_page_template

Get a Cloud page template by ID, including its storage-format body.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `template_id` | yes | string |

### confluence_create_page_from_template

Create a new Cloud page pre-populated with a template's body.  This operation is only available for Confluence Cloud. Fetches the named template and creates a page with its storage-format content.  The page can be edited afterwards via confluence_update_page.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `space_key` | yes | string |
| `title` | yes | string |
| `template_id` | yes | string |
| `parent_id` | no | string |

### confluence_get_page_restrictions

Get view and edit restrictions for a Confluence page.  Returns the current restriction lists for the read (view) and update (edit) operations.  An empty list means the page is unrestricted for that operation.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |

### confluence_set_page_restrictions

Set view and edit restrictions on a Confluence page.  Replaces all existing restrictions with the provided lists.  Omitting all parameters (or passing empty lists) removes all restrictions.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `page_id` | yes | string |
| `read_users` | no | array |
| `read_groups` | no | array |
| `edit_users` | no | array |
| `edit_groups` | no | array |

### confluence_copy_page

Copy a Confluence page to a new location.  On Confluence Cloud the native copy endpoint is used.  On Server/Data Center the page body is fetched and a new page is created manually (attachments are not copied in the Server/DC path).

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `source_page_id` | yes | string |
| `destination_space_key` | yes | string |
| `new_title` | yes | string |
| `destination_parent_id` | no | string |
| `copy_attachments` | no | boolean |

### confluence_check_content_permissions

Check whether a user or group can perform an operation on specific content.  Wraps POST /wiki/rest/api/content/{id}/permission/check.  Note: This tool is only available for Confluence Cloud. Server/Data Center instances use different permission APIs.  Returns a JSON object with a 'hasPermission' boolean indicating whether the subject has the requested permission on the content.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `content_id` | yes | string |
| `user_identifier` | yes | string |
| `operation` | yes | string |
| `subject_type` | no | string |

### confluence_get_space_permissions

List all permission assignments for a Confluence space.  Wraps GET /wiki/api/v2/spaces/{id}/permissions.  Note: This tool is only available for Confluence Cloud. Server/Data Center instances use different permission APIs.  Returns a JSON object with a 'results' list of permission assignment objects. Each entry contains the principal (user or group), the operation permitted, and the target. Use this to audit who has access to a space.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `space_id` | yes | string |
| `limit` | no | integer |
| `cursor` | no | string |
