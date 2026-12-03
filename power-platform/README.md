# Power Platform custom connector

`clausewise.swagger.json` is an OpenAPI 2.0 (Swagger) definition of the two Clausewise
endpoints. Power Automate / Power Apps custom connectors import Swagger 2.0, so this file
can be loaded with **Custom connectors > New custom connector > Import an OpenAPI file**.
It parses and validates as Swagger 2.0 (`tests/test_power_platform.py`); it has **not** been
imported into a Power Platform environment.

| Operation | Endpoint | Use in a flow |
|---|---|---|
| `AskFar` | `POST /ask` | Answer a FAR question with citations, confidence, `needs_human_review` |
| `CheckClauseDates` | `POST /check-clauses` | Flag OUTDATED / UNKNOWN / NO_DATE clause references in document text |

## Before importing

1. Deploy the API (`infra/template.yaml`) and replace `host` with the `ApiUrl` output's host name.
2. Security: the HTTP API uses a JWT authorizer. Register an Entra ID app for the API, set
   `JwtIssuer` / `JwtAudience` at deploy time, and configure the connector's security tab as
   *OAuth 2.0 / Azure Active Directory* with that app's client id and resource URI. GCC High
   tenants use `login.microsoftonline.us` instead of `login.microsoftonline.com` in the
   `authorizationUrl` / `tokenUrl`.

## Example flow: clause-date check on upload

```
Trigger   SharePoint - When a file is created in a folder   (site: Contracting, folder: /Solicitations/Drafts)
Action    SharePoint - Get file content                      (file identifier from the trigger)
Action    Clausewise - Check FAR clause dates in a document  text = file content, source = file name
Condition summary OUTDATED + UNKNOWN + NO_DATE  is greater than 0
  Yes     Data Operation - Select                            findings -> Line, Clause, Cited date, Current date, Status
          Data Operation - Create HTML table                 from the Select output
          Microsoft Teams - Post message in a chat or channel
                                                             "<file name>: <OUTDATED> outdated, <UNKNOWN> unknown,
                                                              <NO_DATE> undated clause references" + the HTML table
  No      Microsoft Teams - Post message                     "<file name>: all <total> clause references current
                                                              as of eCFR <clause_index_issue_date>"
```

Notes

- The example assumes plain-text uploads. For .docx or .pdf drafts add a text-extraction step
  before the Clausewise action (for example an AI Builder text-recognition action, or an
  export to text in the drafting system).
- Keep CUI out of Teams messages: post counts, clause numbers and dates (which are public
  regulation data), not excerpts of the document.
- The same OpenAPI file can serve other low-code tools that import OpenAPI definitions
  (for example UiPath Integration Service connectors or an Appian connected system); those
  integrations were not built here.
