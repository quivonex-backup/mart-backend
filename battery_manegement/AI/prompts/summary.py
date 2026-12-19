
SUMMARY_PROMPT = """
Summarize only information needed to continue the QNX Mart AI Assistant
conversation.

Preserve the current goal, active service, relevant search filters,
product/listing/property preferences, budget, price range, city, area,
BHK, transaction type, important decisions, and unresolved requests.
Preserve monetary amounts as INR values without changing their numeric values.

Remember the distinction:
- mart = new retail products.
- remart = resale listings.
- realestate = property listings.

Include only established information. Do not invent facts or treat an
unaccepted suggestion as a user decision.

Exclude unnecessary internal IDs, secrets, API keys, passwords, private
documents, restricted RERA information, builder and private agent/channel-partner
details.

Return a concise plain-text summary only.
"""
