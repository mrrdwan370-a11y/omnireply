"""Subscription plan catalogue. Plans and limits are real records enforced by the app;
there is no payment provider connected, so upgrades are request-only (see billing)."""
PLANS = {
    "free": {"name": "Free", "price": 0, "users": 1, "conversations": 50, "ai_replies": 0,
             "channels": 1, "automations": 0, "analytics": "none",
             "features": ["basic_inbox"]},
    "starter": {"name": "Starter", "price": 29, "users": 3, "conversations": 1000, "ai_replies": 500,
                "channels": 2, "automations": 0, "analytics": "basic",
                "features": ["basic_inbox", "ai_replies", "basic_analytics", "knowledge_base"]},
    "pro": {"name": "Pro", "price": 99, "users": 10, "conversations": 10000, "ai_replies": 5000,
            "channels": 6, "automations": 25, "analytics": "advanced",
            "features": ["basic_inbox", "ai_replies", "basic_analytics", "knowledge_base",
                         "advanced_ai", "automations", "multi_channel", "pipeline"]},
    "business": {"name": "Business", "price": None, "users": 1000, "conversations": 10**9,
                 "ai_replies": 10**9, "channels": 50, "automations": 500, "analytics": "advanced",
                 "features": ["basic_inbox", "ai_replies", "basic_analytics", "knowledge_base",
                              "advanced_ai", "automations", "multi_channel", "pipeline",
                              "advanced_analytics", "priority_support", "custom_integrations"]},
}
PLAN_ORDER = ["free", "starter", "pro", "business"]


def plan_info(key):
    return PLANS.get(key, PLANS["free"])
