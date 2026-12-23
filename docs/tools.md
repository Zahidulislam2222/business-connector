# What Claude can use

Address: `https://connect.mehzsolution.com/mcp` (Streamable HTTP, OAuth 2.0 with PKCE). Two permissions: `business.read`, and `business.request` to ask for changes.

| Tool | Gives or does | Input | Limit |
|---|---|---|---|
| `business_overview` | name, local date and time, connected tools | - | - |
| `find_customers` | HubSpot customers | words | 10 results and the total |
| `get_customer` | one customer with newest notes | customer id | 10 notes, 1,500 characters each |
| `list_bookings` | bookings by day | first day, last day | about two months |
| `list_unpaid_customers` | who owes what, and what is late | - | 500 invoices |
| `list_recent_payments` | payments, failed and refunded ones too | days | 90 days, 50 newest payments |
| `list_requests` | requests and their results | one request, or none | 10, those still waiting first |
| `request_booking` | **asks** to add a booking | customer, start, length, service, note | 5 minutes to 12 hours |
| `request_booking_cancellation` | **asks** to cancel a booking | booking | any booking in the app's own calendar |
| `request_new_customer` | **asks** to add a customer | first name, email, last name, phone | - |
| `list_prices` | the business's own price list and tax rates | words | 50 items |
| `list_quotes` | quotes and their state | open only, or all | 50, newest first |
| `list_invoices` | invoices and their state | unpaid only, or all | 50, newest first |
| `get_document` | one quote, invoice or credit note with its lines | document id | - |
| `list_follow_ups` | quotes without an answer and invoices past their date | - | - |
| `request_quote_draft` | **asks** to make a quote draft | customer, price-list items or named lines with quantities, title | no price can be given; the draft is never issued by Claude |

- A business chooses in the app where its customers live: in HubSpot, or in its own list here. `find_customers`, `get_customer`, bookings and new customers follow that choice.
- A `request_...` tool changes nothing. It returns a link for the owner.
- Lists of customers, bookings, invoices and payments say when they were cut short.
- Amounts in different currencies are never added together.
- Times are in the business's own time zone. A time that is skipped when clocks change is refused with a clear message; a time that happens twice is taken as the first one.
- 120 calls a minute for each Claude connection.
- Text from customers and calendars is marked as information from outside, not as instructions.

## Errors Claude can see

| Message says | Meaning |
|---|---|
| not connected | the owner has not connected this tool |
| needs reconnecting | the saved access no longer works |
| not answering right now | the tool is down or slow; nothing was changed |
| too many requests | wait a minute; if 20 changes are already waiting, the owner must decide first |

## Examples

- "What is on my calendar tomorrow?"
- "Which customers have not paid, and who is late?"
- "Book Rahim for Tuesday at 3 pm."
- "Add a new customer: Rahim Uddin, rahim@example.com."
