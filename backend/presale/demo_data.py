"""
Sample leads for a demo company, in Pre-sale and in Sale. Start it with fill_demo.py.
Only for a company with "demo" in its name that has no leads yet, so sample data never
gets mixed with real customers.

It also adds a person for each other role. They sign in with the password the Business
Owner has at this moment. All names are made up; the phone numbers start with zeros, so
nobody can be called by mistake.

Every step runs through the same code as the app, only with an earlier date, so values,
stages, timeline and audit log are as if the team had really done it.
"""
from datetime import datetime, timedelta, timezone

from presale import deals, followups, leads, store
from presale.access import ROLES, Ctx, role_permissions
from presale.settings import get_settings

PEOPLE = {
    "presales_executive": ("Kavitha Nair", "executive"), "presales_manager": ("Meena Iyer", "manager"),
    "estimation_engineer": ("Karthik Raja", "engineer"), "sales_executive": ("Ravi Kumar", "salesperson"),
    "sales_manager": ("Divya Nair", "sales"), "accountant": ("Lalitha Rao", "accounts"),
}

# name, place, project, sqft, finish, source, first day and last day (days ago), rating, where it ends, discount
# Where it ends: a stage, or "lost:<stage it was in>:<reason>".
LEADS = [
    ("Suresh Kumar", "Velachery", "new_house", 2400, "standard", "Referral", 205, 160, "hot", "won", 2),
    ("Lakshmi Narayanan", "Adyar", "villa", 3600, "premium", "Website", 190, 145, "hot", "won", 3),
    ("Arun Prakash", "Tambaram", "new_house", 1500, "basic", "Facebook", 182, 150, "warm", "lost:re_client:Price too high", 4),
    ("Fatima Begum", "Porur", "renovation", 1800, "standard", "Walk-in", 168, 128, "hot", "won", 0),
    ("Joseph Antony", "OMR", "apartment", 9000, "standard", "Google Ads", 160, 118, "warm", "lost:re_planning:Chose a competitor", 0),
    ("Deepa Krishnan", "Anna Nagar", "interior", 1400, "premium", "Instagram", 150, 112, "hot", "won", 5),
    ("Vikram Reddy", "ECR", "villa", 4200, "luxury", "Referral", 138, 92, "hot", "won", 2.5),
    ("Anitha Devi", "Medavakkam", "new_house", 1200, "basic", "Phone call", 125, 100, "cold", "lost:follow_up:No budget", 0),
    ("Rahul Mehta", "Guindy", "commercial", 6500, "standard", "Website", 112, 62, "warm", "won", 3),
    ("Kavitha Suresh", "Pallavaram", "new_house", 1800, "standard", "Exhibition", 100, 58, "hot", "won", 0),
    ("Imran Khan", "Perungudi", "renovation", 2200, "standard", "Facebook", 92, 70, "warm", "lost:new_rnr:No reply", 0),
    ("Geetha Balan", "Sholinganallur", "new_house", 2600, "premium", "Referral", 80, 30, "hot", "won", 2),
    ("Naveen Raj", "Chromepet", "new_house", 1650, "standard", "Google Ads", 66, 12, "hot", "accountant_approval", 1),
    ("Revathi Mohan", "Thoraipakkam", "villa", 3200, "premium", "Website", 58, 4, "hot", "accountant_approval", 4),
    ("Dinesh Babu", "Mogappair", "apartment", 7800, "standard", "Walk-in", 52, 3, "hot", "revision", 3),
    ("Shalini Prasad", "Nungambakkam", "commercial", 5200, "premium", "Referral", 46, 5, "hot", "deal_close", 2),
    ("Bala Murugan", "Avadi", "new_house", 1400, "basic", "Phone call", 40, 6, "warm", "projects_visit", 0),
    ("Uma Shankar", "Kelambakkam", "new_house", 2100, "standard", "Instagram", 34, 4, "warm", "re_client", 0),
    ("Ganesh Iyer", "Mylapore", "renovation", 2000, "premium", "Website", 30, 1, "hot", "re_planning", 0),
    ("Senthil Nathan", "Nanganallur", "new_house", 2000, "standard", "Exhibition", 27, 3, "warm", "re_request", 0),
    ("Harini Venkat", "Perambur", "interior", 1250, "standard", "Instagram", 24, 1, "warm", "sale_office_visit", 0),
    ("Manoj Pillai", "Siruseri", "new_house", 2300, "standard", "Google Ads", 20, 2, "hot", "new_appointment", 0),
    ("Sita Raman", "Tiruvanmiyur", "villa", 3000, "premium", "Referral", 16, 3, "warm", "appointment", 0),
    ("Karthika Selvam", "Ambattur", "new_house", 1550, "standard", "Facebook", 11, 2, "warm", "package_sent", 0),
    ("Mohammed Ali", "Royapettah", "commercial", 4000, "standard", "Walk-in", 8, 1, "hot", "follow_up", 0),
    ("Priya Raman", "Velachery", "new_house", 1900, "standard", "Website", 5, 2, "cold", "new_rnr", 0),
    ("Nithya Anand", "Madipakkam", "new_house", 1750, "standard", "Phone call", 3, 3, "", "rnr", 0),
    ("Prakash Raj", "Vadapalani", "interior", 1100, "standard", "Instagram", 1, 1, "", "new_lead", 0),
    ("Sandeep Joshi", "OMR", "villa", 2800, "premium", "Website", 0, 0, "", "new_lead", 0),
]

# What is planned from now on: lead, kind, hours from now, note. The first two are late.
CALLS = [
    ("Bala Murugan", "call", -44, "Ask if the family has decided"), ("Mohammed Ali", "meeting", -20, "Share the package details again"),
    ("Manoj Pillai", "whatsapp", 3, "Send photos of finished houses"), ("Uma Shankar", "call", 26, "Ask for feedback on the plan"),
    ("Sita Raman", "call", 50, "Confirm the appointment time"), ("Karthika Selvam", "email", 74, "Share a sample floor plan"),
]

PER_SQFT = {"basic": 1900, "standard": 2300, "premium": 2900, "luxury": 3600}
SMALL_WORK = {"renovation": 0.6, "interior": 0.5}  # needs less money per sqft than a new building
# The usual way of a lead. TO_SALE, DEAL, ACCOUNTANT and APPROVE are steps of their own.
MAIN = ["follow_up", "package_sent", "appointment", "TO_SALE", "sale_office_visit", "re_request", "re_planning", "re_client",
        "call", "projects_visit", "DEAL", "ACCOUNTANT", "APPROVE"]
SIDE = {
    "new_lead": [], "rnr": ["rnr"], "new_rnr": ["rnr", "new_rnr"], "office_visit": MAIN[:3] + ["office_visit"], "new_appointment": MAIN[:4],
    "sale_follow_up": MAIN[:5] + ["sale_follow_up"], "land_visit": MAIN[:9] + ["land_visit"],
    "deal_close": MAIN[:11], "accountant_approval": MAIN[:12], "revision": MAIN[:12] + ["SEND_BACK"], "won": MAIN,
}


def way_to(stage: str) -> list:
    return SIDE[stage] if stage in SIDE else MAIN[:MAIN.index(stage) + 1]


class NotPossible(Exception):
    """Why this company cannot get sample data."""


class Sample:
    def __init__(self, team: dict, scoring: dict):
        self.team = team
        self.scoring = scoring
        self.real_now = store.now()
        self.clock = self.real_now
        self.ids: dict = {}
        self.owners: dict = {}

    def tick(self) -> datetime:
        """The time now, two seconds after the last time it was asked, so everything stays in order."""
        self.clock += timedelta(seconds=2)
        return self.clock

    def who(self, role: str) -> Ctx:
        return self.team[role]

    async def lead(self, index: int, row: tuple):
        name, place, project, area, finish, source, first, last, rating, goal, discount = row
        lost = goal.split(":") if goal.startswith("lost") else None
        steps = [(self.enquiry, (index, row))]
        if rating:
            steps.append((self.qualify, (name, rating, index)))
        for step in way_to(lost[1] if lost else goal):
            if step == "TO_SALE":
                steps.append((self.to_sale, (name, index)))
            elif step == "call":
                steps.append((self.call, (name,)))
            elif step == "DEAL":
                steps.append((self.deal, (name, row)))
            elif step == "ACCOUNTANT":
                steps.append((self.to_accountant, (name,)))
            elif step in ("APPROVE", "SEND_BACK"):
                steps.append((self.accountant, (name, step == "APPROVE")))
            else:
                steps.append((self.move, (name, step)))
        if lost:
            steps.append((self.lost, (name, lost[2])))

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

    def top(self, row: tuple) -> int:
        _, _, project, area, finish, *_ = row
        return round(area * PER_SQFT[finish] * SMALL_WORK.get(project, 1) / 100000) * 100000

    async def enquiry(self, index: int, row: tuple):
        name, place, project, area, finish, source, *_ = row
        top = self.top(row)
        owner = self.who(["presales_executive", "presales_executive", "presales_manager", "presales_executive"][index % 4])
        made = await leads.add_lead(leads.NewLead(
            name=name, phone=f"00000 00{index + 101}", email="", source=source, project_type=project, location=f"{place}, Chennai",
            area_sqft=area, budget_min=round(top * 0.85 / 100000) * 100000, budget_max=top, notes="Sample lead"), ctx=owner)
        self.ids[name] = made["lead_id"]
        self.owners[name] = owner

    async def qualify(self, name: str, rating: str, index: int):
        place = {"hot": 0, "warm": 1, "cold": 2}[rating]
        answers = {}
        for i, question in enumerate(self.scoring["criteria"]):
            # One answer differs from lead to lead, so the scores are not all the same.
            chosen = place + (1 if i == index % len(self.scoring["criteria"]) else 0)
            answers[question["key"]] = question["options"][min(chosen, len(question["options"]) - 1)]["key"]
        await leads.qualify(self.ids[name], leads.Qualification(answers=answers, decision="qualified", notes=""), ctx=self.who("presales_manager"))

    async def move(self, name: str, stage: str):
        await deals.move_stage(self.ids[name], deals.StageBody(stage=stage), ctx=self.owners[name])

    async def to_sale(self, name: str, index: int):
        sales = self.who("sales_executive" if index % 3 else "sales_manager")
        await deals.send_to_sale(self.ids[name], deals.ToSale(owner_id=sales.uid, note="Appointment fixed with the family."),
                                 ctx=self.owners[name])
        self.owners[name] = sales

    async def call(self, name: str):
        sales = self.owners[name]
        made = await followups.add_followup(self.ids[name], followups.FollowUp(kind="call", due_at=self.clock.isoformat()), ctx=sales)
        await followups.finish_followup(made["followup_id"], followups.Done(
            outcome="They like the plan and have a few questions about the payment stages."), ctx=sales)

    async def deal(self, name: str, row: tuple):
        amount = round(self.top(row) * (1 - row[10] / 100))
        await deals.close_deal(self.ids[name], deals.CloseDeal(amount=amount, notes="Agreement signed."), ctx=self.owners[name])

    async def to_accountant(self, name: str):
        await deals.send_to_accountant(self.ids[name], ctx=self.owners[name])

    async def accountant(self, name: str, approve: bool):
        note = "Advance received." if approve else "The advance amount does not match the agreement."
        await deals.accountant_decision(self.ids[name], deals.Accountant(approve=approve, note=note), ctx=self.who("accountant"))

    async def lost(self, name: str, reason: str):
        person = self.owners[name]
        if person.user["role"] == "sales_executive":
            person = self.who("sales_manager")
        await deals.mark_lost(self.ids[name], deals.Lost(reason=reason), ctx=person)

    async def plans(self):
        """Follow-ups that are still to be done, by the person who has the lead now."""
        self.clock = self.real_now - timedelta(days=2, hours=2)
        for name, kind, hours, note in CALLS:
            due = (self.real_now + timedelta(hours=hours)).astimezone(store.IST).replace(minute=0, second=0, microsecond=0)
            if abs(hours) >= 20:  # another day: in office hours
                due = due.replace(hour=11)
            await followups.add_followup(self.ids[name], followups.FollowUp(kind=kind, due_at=due.isoformat(), notes=note),
                                         ctx=self.owners[name])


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
        for name in ("leads", "activities", "followups"):
            await db[name].delete_many({"lead_id": {"$in": ids}})
        await platform.users.delete_many({"user_id": {"$in": made_users}})
        raise
    finally:
        store.now = real_now
    return {"leads": len(LEADS), "people": [(team[r].user["name"], ROLES[r], team[r].user["email"]) for r in PEOPLE]}
