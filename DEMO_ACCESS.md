# 🎯 Quick Demo Access Guide

## Instant Login - No Google OAuth Required!

**URL:** https://construction.drawlead.com/login

### 📋 Demo Credentials

Demo Access sits behind its own username and password. Once past it, click the role you want to test:

| Role | Email | What You Can Do |
|------|-------|-----------------|
| **Super Admin** | admin@constructionos.com | **Everything!** Create projects, users, approve, manage |
| General Manager | gm@constructionos.com | Final approvals and company-wide overview |
| CRE | cre@constructionos.com | Project onboarding, payment collection |
| Accountant | accountant@constructionos.com | Approve/reject work orders, manage expenses |
| Project Manager | pm@constructionos.com | Create projects, submit work orders |
| Planning | planning@constructionos.com | Create and manage BOQ (budgets), payment schedule |
| Procurement | procurement@constructionos.com | Create purchase orders, assign vendors |
| Site Engineer | engineer@constructionos.com | Submit site receipts with GPS + photos |
| Sr. Site Engineer 1 | srengineer1@constructionos.com | Supervise site engineers on assigned projects |
| Sr. Site Engineer 2 | srengineer2@constructionos.com | Supervise site engineers on assigned projects |
| Jr. Site Engineer | jrengineer@constructionos.com | Site engineer who works under a Sr. Site Engineer (assign both on a project's Team) |
| **Pre-Sales** | presales@constructionos.com | CRM A - Lead qualification, Kanban management |
| **Sales** | sales@constructionos.com | CRM B - Deal management, RE requests |
| Architect | architect@constructionos.com | Designs and drawings |
| HR | hr@constructionos.com | HR portal |
| Client (Raj) | raj@client.com | View-only project portal |
| **Client (Mohan)** | mohan@client.com | View Mohan Home project portal |

## 🚀 Getting Started

### Step 1: Login
1. Go to: https://construction.drawlead.com/login
2. Select "Super Admin" from dropdown (or click quick button)
3. Click "Login as Demo User"
4. You're in! 🎉

### Step 2: Explore Super Admin
Once logged in as Super Admin, you'll see:

**Dashboard** - Shows:
- Total Projects: 1
- Project Value: ₹60L
- Received: ₹25L  
- Balance: ₹25L

**Sidebar Navigation:**
- 📊 Dashboard
- 🏢 Projects
- 📋 Work Orders
- ✅ Approvals (for Accountant)
- 🛒 Procurement
- 📸 Site Receipt (for Engineer)
- 💰 Expenses
- 👥 Users (Super Admin only)
- 🔔 Notifications

### Step 3: Add New Users

1. Click "Users" in sidebar
2. Click "Add User" button
3. Fill in:
   - Email
   - Name
   - Role (dropdown with all 8 roles)
   - Phone (optional)
4. Click "Create User"
5. Done! New user can now login with their email

## 📊 What's Pre-loaded

**Project:** Classic Condo
- Client: Mr. Raj
- Value: ₹60,00,000
- Location: Perumbakkam, Chennai

**BOQ (Budget):**
- Sand: 10 loads @ ₹18,000
- Cement: 500 bags @ ₹420
- Steel: 5 tons @ ₹65,000
- Labour: 100 days @ ₹800

**Work Orders:**
- 1 submitted (awaiting accountant approval)
- 1 approved (ready for procurement)

**Users:** 7 pre-configured users across all roles

## 🎮 Quick Actions to Try

### As Super Admin:
✅ Go to "Users" → Add a new user with any role  
✅ Go to "Projects" → Create a new project  
✅ Go to "Work Orders" → View pending approvals  
✅ Check dashboard metrics

### As Accountant:
✅ Login as accountant@constructionos.com  
✅ Go to "Approvals"  
✅ Approve or reject work orders

### As Project Manager:
✅ Login as pm@constructionos.com  
✅ Go to "Work Orders" → Create new work order  
✅ Submit for approval

### As Client:
✅ Login as raj@client.com  
✅ View project progress (read-only)  
✅ See payments and construction stages

## 💡 Pro Tips

**Switch Users Quickly:**
- Just logout and select different role from login page
- Or use quick access buttons on login screen

**Add Multiple Users:**
- Login as Super Admin
- Go to HR → Users
- Add team members with different roles
- Each can login with their email

**Test Complete Workflow:**
1. PM creates work order
2. Accountant approves
3. Procurement creates PO
4. Engineer submits site receipt
5. Expense auto-creates
6. Dashboard updates

## 🔗 Direct Links

- **Login:** https://construction.drawlead.com/login
- **Dashboard:** https://construction.drawlead.com/dashboard  
- **Projects:** https://construction.drawlead.com/projects
- **Users:** https://construction.drawlead.com/hr-portal?tab=users

## ❓ FAQ

**Q: Do I need to remember passwords?**  
A: No! Just select the email and click login. That's it!

**Q: Can I add my own users?**  
A: Yes! Login as Super Admin → HR → Users → Add User

**Q: What happens to users I create?**  
A: They're saved in the database and can login immediately

**Q: Can I test all roles?**  
A: Absolutely! Just logout and login with different email

**Q: Is data persistent?**  
A: Yes, everything is saved in MongoDB

---

**🎉 Start exploring now: https://construction.drawlead.com/login**
