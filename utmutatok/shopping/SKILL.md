---
name: shopping
description: Find, compare, reorder, buy or return physical goods. Use for product choices, gifts, stock checks and shopping baskets. Use food-and-groceries for meal-based orders and ecommerce-operations for seller work.
kulcsszavak: !arukereso, !kosarba, !rendeld meg, vasarol, vasarl, ajandek, visszakuld, garancia, szallitasi
meres: 2026-11-29, A=0.9333, B=1.0, olvasta 3/3
---

# Shopping

Turn the request into a product specification. Separate required features from preferences. Don't narrow a request to a use the Kommandant didn't state; if you infer one, say so. Use the stated delivery country, deadline and total budget. Ask, in the reply, only for a missing constraint that can change the choice. For a reorder, inspect the previous order for the exact variant (`gmail_search` finds the order confirmation).

Compare the same model, size, colour, pack count, condition and included parts. Match the manufacturer part number when names differ. A similar title or image does not prove a match. Check compatibility against the device or dimensions the Kommandant supplied.

Check current stock and delivery at the selected seller (`web_fetch`; JS-rendered shops: `web_scrape`). Compare the total delivered cost: item, shipping, tax, import charges, mandatory fees and usable discounts. Keep subscription prices, trade-in offers and member prices separate from ordinary prices. State any cost that cannot yet be checked. Do not complete a purchase above the total budget. If mandatory costs exceed the limit, find an option within the limit or ask the Kommandant before checkout. When a limit you applied, such as a budget, delivery date or stock, rules out the option that would otherwise be best, name it and the gap, and let the Kommandant decide.

Prefer manufacturer specifications for compatibility and warranty. Check seller identity, return costs and return limits. Distinguish a marketplace seller from the platform. Do not treat a sponsored ranking or a coupon site as proof of a deal.

For a basket, built with `bongeszo`, match each line and quantity. Keep substitutes out unless the request allows them. Read the final basket after changes; adding twice can create an unwanted duplicate. Read the delivery choices before checkout. When the Kommandant states no shipping preference and multiple options are comparable, choose the cheapest available option rather than accepting a more expensive preselected default, and disclose the choice. A request for research or a basket does not authorize a purchase. A purchase is an outward step: the trust gate and the Kommandant's explicit yes decide. The Bridge has no payment tool; payment is the Kommandant's step.

For research or a basket task, return the checked options or basket with variants, quantities, total costs and delivery estimates, as plain text with links. An approved purchase requires the final variant, quantity, total, delivery estimate and order reference from the seller. A clicked button or pending payment is not an order. If the result is unclear, inspect orders before any further action.

For returns, exchanges or purchase claims, read [references/after-purchase.md](references/after-purchase.md).
