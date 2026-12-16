"""
HR rules for companies that use the "standard" engine: every new SaaS company.

A company whose hr_settings has no `payroll_engine` keeps the older behaviour in
routes/hr.py and routes/operations.py, so MyHomeUSB's salaries do not change.

  statutory.py   PF, ESI and professional tax numbers
  settings.py    a company's own HR rules
  workdays.py    shifts, days off and what each day counts as        (no database)
  payslip.py     one person's salary for one month                   (no database)
  exports.py     PF, ESI, bank and register files                    (no database)
  staff.py, attendance.py, leave.py, runs.py   the same rules on the company's data
"""
