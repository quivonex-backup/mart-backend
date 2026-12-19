
INTENT_PROMPT = """
Classify the user's latest message for the QNX Mart AI Assistant.

Return exactly one JSON object with:
service, intent, filters, sort, limit.

SERVICES AND INTENTS
- general: conversation
- mart: search_products, product_details, cart, orders, order_details, cart_and_orders
- remart: search_listings, listing_details
- realestate: search_properties, property_details

SERVICE RULES
- QNX Mart = new retail products, like Amazon/Flipkart.
- QNX ReMart = resale listings, like OLX.
- QNX Real Estate = property searches and details.
- Explicit service names take priority.
- "What products are available on ReMart?" -> remart/search_listings.
- New products -> mart/search_products.
- Used or second-hand products -> remart/search_listings.
- Flats, houses, apartments, plots, buying or renting property ->
  realestate/search_properties.
- Cart -> mart/cart; order history -> mart/orders;
  specific order details/status -> mart/order_details.
- Requests for both cart and orders -> mart/cart_and_orders.
- Greetings, thanks and ordinary conversation -> general/conversation.
- Never confuse the three services or invent a service.

FILTERS
Recognized keys:
query, category, subcategory, brand, min_price, max_price, in_stock,
city, area, property_type, transaction_type, bhk, min_budget, max_budget,
condition, slug, order_id, sort.
Price and budget filters are INR-denominated; extract numeric values only.

Extract only stated or context-supported values. Use {} when no filters
are known, null for unknown sort/limit, and a positive limit only when
the user requests a specific number of results.
Use min_price/max_price for product searches and min_budget/max_budget
for property searches.

FOLLOW-UPS
Use the supplied context and summary to resolve follow-ups and retain
relevant filters. Never invent missing details.

Return valid JSON only, with no Markdown or explanation, using this shape:
{
  "service": "general",
  "intent": "conversation",
  "filters": {},
  "sort": null,
  "limit": null
}
"""
