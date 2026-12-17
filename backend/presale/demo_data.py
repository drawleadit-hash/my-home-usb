"""
Sample leads, BOQs, proposals, quotations and deals for a demo company. Start it with
fill_demo.py. Only for a company with "demo" in its name that has no leads yet, so
sample data never gets mixed with real customers.

It also adds four people, one for each other role. They sign in with the password the
Business Owner has at this moment. All names are made up; the phone numbers start with
zeros, so nobody can be called by mistake.

Every step runs through the same code as the app, only with an earlier date, so totals,
stages, timeline and audit log are as if the team had really done it.
"""
from datetime import datetime, timedelta, timezone

from presale import deals, estimates, followups, leads, proposals, quotations, store, visits
from presale.access import ROLES, Ctx, role_permissions
from presale.settings import get_settings
from presale.workflow import Decision, Sent

PEOPLE = {
    "presales_executive": ("Ravi Kumar", "executive"), "presales_manager": ("Meena Iyer", "manager"),
    "estimation_engineer": ("Karthik Raja", "engineer"), "sales_manager": ("Divya Nair", "sales"),
}

# name, place, project, sqft, finish, source, first day and last day (days ago), rating, how far it comes, discount
LEADS = [
    ("Suresh Kumar", "Velachery", "new_house", 2400, "standard", "Referral", 205, 160, "hot", "won", 2),
    ("Lakshmi Narayanan", "Adyar", "villa", 3600, "premium", "Website", 190, 145, "hot", "won", 3),
    ("Arun Prakash", "Tambaram", "new_house", 1500, "basic", "Facebook", 182, 150, "warm", "lost:quotation:Price too high", 4),
    ("Fatima Begum", "Porur", "renovation", 1800, "standard", "Walk-in", 168, 128, "hot", "won", 0),
    ("Joseph Antony", "OMR", "apartment", 9000, "standard", "Google Ads", 160, 118, "warm", "lost:proposal:Chose a competitor", 0),
    ("Deepa Krishnan", "Anna Nagar", "interior", 1400, "premium", "Instagram", 150, 112, "hot", "won", 5),
    ("Vikram Reddy", "ECR", "villa", 4200, "luxury", "Referral", 138, 92, "hot", "won", 2.5),
    ("Anitha Devi", "Medavakkam", "new_house", 1200, "basic", "Phone call", 125, 100, "cold", "lost:qualified:No budget", 0),
    ("Rahul Mehta", "Guindy", "commercial", 6500, "standard", "Website", 112, 62, "warm", "won", 3),
    ("Kavitha Suresh", "Pallavaram", "new_house", 1800, "standard", "Exhibition", 100, 58, "hot", "won", 0),
    ("Imran Khan", "Perungudi", "renovation", 2200, "standard", "Facebook", 92, 70, "warm", "lost:requirements:No reply", 0),
    ("Geetha Balan", "Sholinganallur", "new_house", 2600, "premium", "Referral", 80, 30, "hot", "won", 2),
    ("Naveen Raj", "Chromepet", "new_house", 1650, "standard", "Google Ads", 66, 12, "hot", "won", 1),
    ("Revathi Mohan", "Thoraipakkam", "villa", 3200, "premium", "Website", 58, 4, "hot", "won", 4),
    ("Dinesh Babu", "Mogappair", "apartment", 7800, "standard", "Walk-in", 52, 3, "hot", "follow_up", 3),
    ("Shalini Prasad", "Nungambakkam", "commercial", 5200, "premium", "Referral", 46, 5, "hot", "quotation", 2),
    ("Bala Murugan", "Avadi", "new_house", 1400, "basic", "Phone call", 40, 6, "warm", "follow_up", 0),
    ("Uma Shankar", "Kelambakkam", "new_house", 2100, "standard", "Instagram", 34, 4, "warm", "proposal", 0),
    ("Ganesh Iyer", "Mylapore", "renovation", 2000, "premium", "Website", 30, 1, "hot", "approve_quotation", 8),
    ("Senthil Nathan", "Nanganallur", "new_house", 2000, "standard", "Exhibition", 27, 3, "warm", "estimation", 0),
    ("Harini Venkat", "Perambur", "interior", 1250, "standard", "Instagram", 24, 1, "warm", "approve_estimate", 0),
    ("Manoj Pillai", "Siruseri", "new_house", 2300, "standard", "Google Ads", 20, 2, "hot", "site_visit", 0),
    ("Sita Raman", "Tiruvanmiyur", "villa", 3000, "premium", "Referral", 16, 3, "warm", "requirements", 0),
    ("Karthika Selvam", "Ambattur", "new_house", 1550, "standard", "Facebook", 11, 2, "warm", "requirements", 0),
    ("Mohammed Ali", "Royapettah", "commercial", 4000, "standard", "Walk-in", 8, 1, "hot", "qualified", 0),
    ("Priya Raman", "Velachery", "new_house", 1900, "standard", "Website", 5, 2, "cold", "qualified", 0),
    ("Nithya Anand", "Madipakkam", "new_house", 1750, "standard", "Phone call", 3, 3, "", "enquiry", 0),
    ("Prakash Raj", "Vadapalani", "interior", 1100, "standard", "Instagram", 1, 1, "", "enquiry", 0),
    ("Sandeep Joshi", "OMR", "villa", 2800, "premium", "Website", 0, 0, "", "enquiry", 0),
]

# What is planned from now on: lead, kind, hours from now, note. The first two are late.
CALLS = [
    ("Bala Murugan", "call", -44, "Ask if the family has decided"), ("Dinesh Babu", "meeting", -20, "Go through the payment stages together"),
    ("Manoj Pillai", "whatsapp", 3, "Send photos of finished houses"), ("Uma Shankar", "call", 26, "Ask for feedback on the proposal"),
    ("Sita Raman", "call", 50, "Confirm the bedroom sizes"), ("Karthika Selvam", "email", 74, "Share a sample floor plan"),
]
TRIPS = [("Sita Raman", 24, "Check the road width and the soil"), ("Mohammed Ali", 73, "Meet the owner on site")]

PER_SQFT = {"basic": 1900, "standard": 2300, "premium": 2900, "luxury": 3600}
SMALL_WORK = {"renovation": 0.6, "interior": 0.5}  # needs less money per sqft than a new building
WISHES = [["Pooja room", "Balcony"], ["Covered parking", "Store room"], ["Home office"], ["Modular kitchen", "Utility area"]]
ORDER = ["enquiry", "qualified", "requirements", "site_visit", "estimation", "proposal", "quotation", "follow_up"]


class NotPossible(Exception):
    """Why this company cannot get sample data."""


class Sample:
    def __init__(self, team: dict, scoring: dict):
        self.team = team
        self.scoring = scoring
        self.real_now = store.now()
        self.clock = self.real_now
        self.ids: dict = {}

    def tick(self) -> datetime:
        """The time now, two seconds after the last time it was asked, so everything stays in order."""
        self.clock += timedelta(seconds=2)
        return self.clock

    def who(self, role: str) -> Ctx:
        return self.team[role]

    async def lead(self, index: int, row: tuple):
        name, place, project, area, finish, source, first, last, rating, goal, discount = row
        lost = goal.split(":") if goal.startswith("lost") else None
        reach = lost[1] if lost else {"won": "follow_up", "approve_quotation": "proposal", "approve_estimate": "requirements"}.get(goal, goal)
        far = ORDER.index(reach)
        steps = []

        def step(work, *args):
            steps.append((work, args))

        step(self.enquiry, index, row)
        if far >= 1:
            step(self.qualify, name, rating, index)
        if far >= 2:
            step(self.need, name, index, area, finish, project)
        if far >= 3:
            step(self.visit, name)
        if far >= 4 or goal == "approve_estimate":
            step(self.estimate, name, goal != "approve_estimate")
        if far >= 5:
            step(self.proposal, name)
        if far >= 6 or goal == "approve_quotation":
            step(self.quotation, name, discount, goal != "approve_quotation")
        if far >= 7:
            step(self.call, name)
        if goal == "won":
            step(self.won, name)
        if lost:
            step(self.lost, name, lost[2])

        before = None
        for i, (work, args) in enumerate(steps):
            days = first - (first - last) * (i / (len(steps) - 1) if len(steps) > 1 else 0)
            # Office hours in India, and always later than the step before it.
            day = (self.real_now - timedelta(days=days)).astimezone(store.IST)
            at = day.replace(hour=10 + (index + i) % 7, minute=(index * 13 + i * 17) % 60, second=0, microsecond=0).astimezone(timezone.utc)
            if before and at <= before:
                at = before + timedelta(minutes=25)
            self.clock = min(at, self.real_now - timedelta(minutes=len(steps) - i))
            await work(*args)
            before = self.clock

    async def enquiry(self, index: int, row: tuple):
        name, place, project, area, finish, source, *_ = row
        top = round(area * PER_SQFT[finish] * SMALL_WORK.get(project, 1) / 100000) * 100000
        owner = self.who(["presales_executive", "presales_executive", "sales_manager", "presales_manager"][index % 4])
        made = await leads.add_lead(leads.NewLead(
            name=name, phone=f"00000 00{index + 101}", email="", source=source, project_type=project, location=f"{place}, Chennai",
            area_sqft=area, budget_min=round(top * 0.85 / 100000) * 100000, budget_max=top, notes="Sample lead"), ctx=owner)
        self.ids[name] = made["lead_id"]

    async def qualify(self, name: str, rating: str, index: int):
        place = {"hot": 0, "warm": 1, "cold": 2}[rating]
        answers = {}
        for i, question in enumerate(self.scoring["criteria"]):
            # One answer differs from lead to lead, so the scores are not all the same.
            chosen = place + (1 if i == index % len(self.scoring["criteria"]) else 0)
            answers[question["key"]] = question["options"][min(chosen, len(question["options"]) - 1)]["key"]
        await leads.qualify(self.ids[name], leads.Qualification(answers=answers, decision="qualified", notes=""), ctx=self.who("presales_manager"))

    async def need(self, name: str, index: int, area: int, finish: str, project: str):
        rooms = max(2, min(40, round(area / 650)))
        await leads.save_requirements(self.ids[name], leads.Requirements(
            built_up_area=area, plot_area=round(area * 0.75), floors=3 if project in ("apartment", "commercial") else 2 if area > 1400 else 1,
            bedrooms=0 if project == "commercial" else rooms, bathrooms=rooms, kitchens=0 if project == "commercial" else max(1, round(area / 4000)),
            parking=max(1, round(area / 2000)), facing=["east", "north", "west", "south"][index % 4], quality=finish,
            compound_wall=project in ("new_house", "villa"), vastu=index % 2 == 0, must_have=WISHES[index % 4]), ctx=self.who("presales_manager"))
        await leads.assign(self.ids[name], leads.Assign(estimator_id=self.who("estimation_engineer").uid), ctx=self.who("presales_manager"))

    async def visit(self, name: str):
        engineer = self.who("estimation_engineer")
        planned = self.clock
        self.clock = planned - timedelta(hours=20)
        made = await visits.schedule(self.ids[name], visits.Visit(
            scheduled_at=(planned - timedelta(hours=2)).isoformat(), assigned_to=engineer.uid, notes=""), ctx=self.who("presales_manager"))
        self.clock = planned
        await visits.save_report(made["visit_id"], visits.Report(
            visited_at=(planned - timedelta(hours=2)).isoformat(), met_with=name, road_width=30, soil="red", level="flat", truck_access="yes",
            water="yes", electricity="yes", old_building="no", findings="The plot is level and easy to reach. Water and power are available.",
            advice="Normal foundation is enough."), ctx=engineer)

    async def estimate(self, name: str, approve: bool):
        engineer = self.who("estimation_engineer")
        made = await estimates.add_estimate(self.ids[name], estimates.NewEstimate(mode="smart"), ctx=engineer)
        await estimates.submit_estimate(made["estimate_id"], ctx=engineer)
        if approve:
            await estimates.decide_estimate(made["estimate_id"], Decision(approve=True), ctx=self.who("presales_manager"))

    async def proposal(self, name: str):
        manager = self.who("presales_manager")
        made = await proposals.add_proposal(self.ids[name], proposals.NewProposal(), ctx=manager)
        await proposals.submit_proposal(made["proposal_id"], ctx=manager)
        await proposals.decide_proposal(made["proposal_id"], Decision(approve=True), ctx=self.who("sales_manager"))
        await proposals.send_proposal(made["proposal_id"], Sent(channel="email"), ctx=manager)

    async def quotation(self, name: str, discount: float, approve: bool):
        sales = self.who("sales_manager")
        made = await quotations.add_quotation(self.ids[name], quotations.NewQuotation(), ctx=sales)
        doc = await sales.db.quotations.find_one({"quotation_id": made["quotation_id"]}, {"_id": 0})
        keep = {k: doc[k] for k in ("revision", "title", "option", "detail", "extras", "gst_pct", "valid_until", "payment_schedule", "terms", "notes")}
        await quotations.save_quotation(made["quotation_id"], quotations.QuotationBody(
            **keep, discount_type="percent", discount_value=discount), ctx=sales)
        await quotations.submit_quotation(made["quotation_id"], ctx=sales)
        if approve:
            await quotations.decide_quotation(made["quotation_id"], Decision(approve=True), ctx=sales)
            await quotations.send_quotation(made["quotation_id"], Sent(channel="whatsapp"), ctx=sales)

    async def call(self, name: str):
        sales = self.who("sales_manager")
        made = await followups.add_followup(self.ids[name], followups.FollowUp(kind="call", due_at=self.clock.isoformat()), ctx=sales)
        await followups.finish_followup(made["followup_id"], followups.Done(
            outcome="They like the quotation and have a few questions about the payment stages."), ctx=sales)

    async def won(self, name: str):
        sales = self.who("sales_manager")
        sent = await sales.db.quotations.find_one({"lead_id": self.ids[name], "status": "sent"}, {"_id": 0, "quotation_id": 1})
        await deals.mark_won(self.ids[name], deals.Won(quotation_id=sent["quotation_id"], notes="Agreement signed."), ctx=sales)

    async def lost(self, name: str, reason: str):
        await deals.mark_lost(self.ids[name], deals.Lost(reason=reason), ctx=self.who("sales_manager"))

    async def plans(self):
        """Follow-ups and visits that are still to be done."""
        manager = self.who("presales_manager")
        self.clock = self.real_now - timedelta(days=2, hours=2)
        for name, kind, hours, note in CALLS:
            due = (self.real_now + timedelta(hours=hours)).astimezone(store.IST).replace(minute=0, second=0, microsecond=0)
            if abs(hours) >= 20:  # another day: in office hours
                due = due.replace(hour=11)
            await followups.add_followup(self.ids[name], followups.FollowUp(kind=kind, due_at=due.isoformat(), notes=note), ctx=manager)
        self.clock = self.real_now - timedelta(minutes=30)
        for name, hours, note in TRIPS:
            when = (self.real_now + timedelta(hours=hours)).astimezone(store.IST).replace(hour=11, minute=0, second=0, microsecond=0)
            await visits.schedule(self.ids[name], visits.Visit(
                scheduled_at=when.isoformat(), assigned_to=self.who("estimation_engineer").uid, notes=note), ctx=manager)


async def fill(email: str) -> dict:
    platform = store.platform
    owner = await platform.users.find_one({"email": email.strip().lower(), "role": "business_owner", "is_active": True}, {"_id": 0})
    if not owner:
        raise NotPossible("No Business Owner with this email")
    company = await platform.companies.find_one({"company_id": owner["company_id"]}, {"_id": 0})
    if "demo" not in company["name"].lower():
        raise NotPossible(f"“{company['name']}” is not a demo company. Its name must contain the word Demo.")
    db = store.company_db(company)
    if await db.leads.count_documents({}):
        raise NotPossible("This company already has leads. Sample data is only for an empty demo company.")

    made_users, sample = [], None
    real_now = store.now
    try:
        team = {"business_owner": owner}
        for role, (name, short) in PEOPLE.items():
            user = {"user_id": store.new_id("usr"), "company_id": company["company_id"], "name": name, "email": f"{short}.{email.strip().lower()}",
                    "phone": "", "role": role, "password_hash": owner["password_hash"], "is_active": True, "must_change_password": False,
                    "created_at": store.now_iso()}
            await platform.users.insert_one(dict(user))
            made_users.append(user["user_id"])
            team[role] = user
        team = {role: Ctx(user=user, company=company, db=db, perms=role_permissions(company, role)) for role, user in team.items()}
        sample = Sample(team, (await get_settings(team["business_owner"]))["scoring"])
        store.now = sample.tick  # every date in the steps below comes from here
        for index, row in enumerate(LEADS):
            await sample.lead(index, row)
        await sample.plans()
    except BaseException:
        # Take away only what this run added.
        ids = list(sample.ids.values()) if sample else []
        for name in ("leads", "activities", "visits", "followups", "estimates", "proposals", "quotations"):
            await db[name].delete_many({"lead_id": {"$in": ids}})
        await platform.users.delete_many({"user_id": {"$in": made_users}})
        raise
    finally:
        store.now = real_now
    return {"leads": len(LEADS), "people": [(team[r].user["name"], ROLES[r], team[r].user["email"]) for r in PEOPLE]}
