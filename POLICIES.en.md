# Privacy and cookies
Updated: 12 September 2026. Service: DocAgent.

## Controller and contact
**Uchet Raskhodov S.L.** — uchetraskhodov@gmail.com.

## Data and purposes
We process your name, email, account ID, registration date, bcrypt password hash, uploaded receipt images, extracted merchant/date/category/amount, manual expenses and corrections. We also process assistant questions and answers, session identifiers, activity times, a hash of the browser User-Agent, authentication attempts and verification codes.

This supports account access, email verification, expense storage, receipt recognition, categorisation, calculations and assistance. Service delivery is necessary to provide the requested functionality; access protection serves the controller’s legitimate security interest. Remembering sign-in is optional. Accepting cookies is not permission for advertising or model training.

## Processing and recipients
Apple Vision processes receipts on the application server. Local Qwen3 through Ollama receives questions, limited conversation history and expense information prepared by the application. Receipt images are not sent to Qwen3 or OpenAI. No model-training mechanism using conversations is connected. Calculations are performed by the application; explanations may be wrong and should be checked against receipts. The assistant does not independently change expenses or make legally significant decisions.

“Local” means the server computer, which may belong to the service operator. The configured SMTP provider receives the recipient address and verification email contents (Gmail SMTP is the default configuration). When merchant search is enabled, Brave Search receives the inferred merchant name and Spanish search context, not the full receipt image, expense table or account email. Recognition may produce an incorrect merchant name. Authorised administrators may access server data for maintenance and support. User interface access is restricted to the current account.

Provider terms, hosting countries and safeguards for international transfers must be confirmed for the production configuration before public launch.

## Retention and deletion
Accounts, expenses and images are stored on the server without automatic age-based deletion. Contact us to request deletion. Deleting an expense row does not necessarily delete its original image or backups. Backups are not automatically rotated.

Conversation history is held in the current application session, limited to the latest 20 messages and cleared using “Clear conversation”, on sign-out or session termination. Model memory lifetime is not a guarantee of erasure from the computer. Sessions last at most 7 days and expire after 30 minutes of inactivity. Verification codes are valid for 15 minutes; expiry does not necessarily delete the record immediately. Authentication attempts older than 24 hours are cleaned during subsequent checks.

## Your rights
Where applicable, request access, correction, deletion, restriction, portability, objection or withdrawal of consent at the contact address. Identity verification may be needed. Withdrawal does not affect prior lawful processing. Rights are subject to legal conditions and exceptions. You may complain to [AEPD](https://www.aepd.es/) or another competent supervisory authority.

## Cookies and preferences
Cookies are browser records, not your receipt images or expense database.

| Cookie | Purpose | Duration |
| --- | --- | --- |
| docagent_session | Random sign-in identifier, set after login if accepted | Up to 7 days; removed on logout or rejection |
| docagent_cookie_consent | Remembers acceptance or rejection | 180 days |
| docagent_language | Remembers your selected interface language | 180 days |
| _streamlit_xsrf | Technical request-forgery protection when enabled | Browser-session cookie |

“Accept” enables remembered sign-in. “Reject” allows use without remembered sign-in after refresh. The preference cookie also stores rejection. Technical security cookies work independently. Language preference is saved when you change it. No advertising cookies or third-party web analytics are connected in the application’s own implementation.

Use “Change cookie preferences” below to change your choice. Rejection removes the sign-in cookie; the current open session may remain active. Delete site data in browser settings to remove cookies; doing so does not delete server expenses. Blocking technical cookies may affect functionality. Sign-in and preference cookies are HttpOnly and Secure on HTTPS; localhost development may use HTTP.

## Document status
This describes the current implementation. Before public launch, add the controller’s address, confirm provider processing arrangements and define deletion and backup retention periods. This text will be updated when processing changes.
