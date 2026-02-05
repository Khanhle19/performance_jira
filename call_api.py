import requests
from requests.auth import HTTPBasicAuth
import pandas as pd
import plotly.express as px
import os
from dotenv import load_dotenv

load_dotenv()

# ================= CONFIG =================
JIRA_DOMAIN = os.getenv("JIRA_DOMAIN")
EMAIL = os.getenv("EMAIL")
API_TOKEN = os.getenv("API_TOKEN")

BOARD_ID = int(os.getenv("BOARD_ID", 1))
TEAM_SIZE = int(os.getenv("TEAM_SIZE", 7))
CAPACITY_PER_PERSON = int(os.getenv("CAPACITY_PER_PERSON", 80))
# ==========================================


auth = HTTPBasicAuth(EMAIL, API_TOKEN)
headers = {"Accept": "application/json"}


# -------- Get Jira Configuration (working hours) ----------
try:
    config_url = f"{JIRA_DOMAIN}/rest/api/2/configuration"
    config_response = requests.get(config_url, headers=headers, auth=auth)
    if config_response.status_code == 200:
        config = config_response.json()
        print("\n=== JIRA TIME TRACKING CONFIGURATION ===")
        print(f"Time Tracking: {config.get('timeTrackingConfiguration', {})}")
        working_hours = config.get('timeTrackingConfiguration', {}).get('workingHoursPerDay', 8)
        working_days = config.get('timeTrackingConfiguration', {}).get('workingDaysPerWeek', 5)
        print(f"Working Hours Per Day: {working_hours}")
        print(f"Working Days Per Week: {working_days}")
        print("=" * 40)
    else:
        print(f"\nWarning: Could not fetch Jira config (status {config_response.status_code})")
        working_hours = 8  # Default
except Exception as e:
    print(f"\nWarning: Error fetching Jira config: {e}")
    working_hours = 8  # Default


# -------- 1. Get active sprint ----------
sprint_url = f"{JIRA_DOMAIN}/rest/agile/1.0/board/{BOARD_ID}/sprint?state=active"
sprint = requests.get(sprint_url, headers=headers, auth=auth).json()

if not sprint["values"]:
    print("No active sprint")
    exit()

SPRINT_ID = sprint["values"][0]["id"]
SPRINT_NAME = sprint["values"][0]["name"]

print("Active sprint:", SPRINT_NAME)


# -------- 2. Get issues in sprint ----------
issues_url = f"{JIRA_DOMAIN}/rest/agile/1.0/sprint/{SPRINT_ID}/issue"

issues = []
start = 0

while True:
    params = {
        "startAt": start, 
        "maxResults": 50,
        "fields": "assignee,status,timeoriginalestimate,timespent,timeestimate,aggregatetimeoriginalestimate,aggregatetimespent"
    }
    data = requests.get(issues_url, headers=headers, auth=auth, params=params).json()

    issues.extend(data["issues"])
    if start + len(data["issues"]) >= data["total"]:
        break
    start += 50


rows = []

# Debug: Check multiple issues to understand time format
if issues:
    print("\n=== DEBUG: Sample Issues Time Tracking ===")
    for idx, issue in enumerate(issues[:5]):  # Check first 5 issues
        fields = issue["fields"]
        print(f"\nIssue {idx + 1}: {issue.get('key')}")
        print(f"  Status: {fields.get('status', {}).get('name')}")
        
        orig_est = fields.get("timeoriginalestimate")
        print(f"  Original Estimate (seconds): {orig_est}")
        if orig_est:
            print(f"    = {orig_est / 3600:.2f} hours (÷3600)")
            print(f"    = {orig_est / 86400:.2f} days (÷86400 for 24h days)")
            print(f"    = {orig_est / 28800:.2f} days (÷28800 for 8h workdays)")
        
        time_spent = fields.get("timespent")
        print(f"  Time Spent (seconds): {time_spent}")
        if time_spent:
            print(f"    = {time_spent / 3600:.2f} hours")
    print("=" * 60)

print(f"\n=== DEBUG: All Issues Summary ===")
print(f"Total issues in sprint: {len(issues)}")

for i in issues:
    fields = i["fields"]

    assignee = fields["assignee"]["displayName"] if fields["assignee"] else "Unassigned"
    status = fields["status"]["name"]

    estimate = fields.get("timeoriginalestimate") or 0
    spent = fields.get("timespent") or 0

    rows.append({
        "key": i.get("key"),
        "user": assignee,
        "status": status,
        "estimate_h": estimate / 3600
    })

# Debug: Show detailed breakdown
print("\n=== DEBUG: Issues with Estimates ===")
print(f"{'Key':<12} {'Assignee':<20} {'Status':<15} {'Est (h)':<10}")
print("-" * 60)
for row in rows[:10]:  # Show first 10 issues
    print(f"{row['key']:<12} {row['user']:<20} {row['status']:<15} {row['estimate_h']:<10.1f}")
if len(rows) > 10:
    print(f"... and {len(rows) - 10} more issues")
print("=" * 60)


df = pd.DataFrame(rows)

# -------- 3. Create pivot table: User vs Status --------
# Pivot: rows = users, columns = status, values = estimate hours
pivot = df.pivot_table(
    index='user', 
    columns='status', 
    values='estimate_h', 
    aggfunc='sum', 
    fill_value=0
)

# Define status order
status_order = ['To Do', 'BLOCKED', 'In Progress', 'In Review', 'Done']

# Reorder columns based on status_order (only include columns that exist)
existing_columns = [col for col in status_order if col in pivot.columns]
# Add any other columns not in status_order
other_columns = [col for col in pivot.columns if col not in status_order]
pivot = pivot[existing_columns + other_columns]

# Add total column
pivot['TOTAL'] = pivot.sum(axis=1)

print("\n=== ESTIMATE BREAKDOWN: User vs Status (hours) ===")
print(pivot.to_string())
print("=" * 80)

# -------- 4. Summary by Status --------
status_summary = df.groupby("status")["estimate_h"].sum().sort_values(ascending=False)
print("\n=== ESTIMATE BY STATUS ===")
for status, hours in status_summary.items():
    print(f"{status:<20} {hours:>8.1f} h")
print(f"{'TOTAL':<20} {status_summary.sum():>8.1f} h")
print("=" * 80)

# -------- 5. Summary by User --------
user_summary = df.groupby("user")["estimate_h"].sum().sort_values(ascending=False)
print("\n=== ESTIMATE BY USER ===")
for user, hours in user_summary.items():
    print(f"{user:<25} {hours:>8.1f} h")
print(f"{'TOTAL':<25} {user_summary.sum():>8.1f} h")
print("=" * 80)


# -------- 6. Charts ----------

# Chart 1: Estimate by User (bar chart)
user_total = df.groupby("user")["estimate_h"].sum().reset_index()
user_total = user_total.sort_values("estimate_h", ascending=False)
fig1 = px.bar(
    user_total, 
    x="user", 
    y="estimate_h",
    title=f"Original Estimate by User - {SPRINT_NAME}",
    labels={"estimate_h": "Estimate (hours)", "user": "Team Member"},
    text="estimate_h"
)
fig1.update_traces(texttemplate='%{text:.1f}h', textposition='outside')

# Chart 2: Stacked bar - User vs Status
pivot_long = df.groupby(["user", "status"])["estimate_h"].sum().reset_index()
fig2 = px.bar(
    pivot_long,
    x="user",
    y="estimate_h",
    color="status",
    title=f"Estimate Breakdown by User and Status - {SPRINT_NAME}",
    labels={"estimate_h": "Estimate (hours)", "user": "Team Member", "status": "Status"},
    text="estimate_h",
    barmode="stack"
)
fig2.update_traces(texttemplate='%{text:.1f}h', textposition='inside')

# Chart 3: Pie chart - Status distribution
status_total = df.groupby("status")["estimate_h"].sum().reset_index()
fig3 = px.pie(
    status_total,
    names="status",
    values="estimate_h",
    title=f"Estimate Distribution by Status - {SPRINT_NAME}",
    hole=0.3
)
fig3.update_traces(texttemplate='%{label}<br>%{value:.1f}h<br>(%{percent})', textposition='outside')


# -------- 7. Export HTML ----------
from plotly.subplots import make_subplots
import plotly.graph_objects as go

# Create HTML with better formatting
html = f"""
<html>
<head>
    <title>Jira Sprint Dashboard - {SPRINT_NAME}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; }}
        h1 {{ color: #0052CC; }}
        h2 {{ color: #172B4D; margin-top: 40px; }}
        table {{ border-collapse: collapse; margin: 20px 0; }}
        th, td {{ border: 1px solid #ddd; padding: 8px; text-align: right; }}
        th {{ background-color: #0052CC; color: white; }}
        td:first-child {{ text-align: left; }}
    </style>
</head>
<body>
    <h1>Jira Sprint Dashboard - {SPRINT_NAME}</h1>
    
    <h2>📊 Summary</h2>
    <table>
        <tr><th>Metric</th><th>Value</th></tr>
        <tr><td>Total Estimate</td><td>{user_summary.sum():.1f} hours</td></tr>
        <tr><td>Team Size</td><td>{len(user_summary)} members</td></tr>
        <tr><td>Total Issues</td><td>{len(df)} issues</td></tr>
    </table>
    
    <h2>👥 Estimate by User</h2>
    <table>
        <tr><th>User</th><th>Estimate (h)</th></tr>
"""

for user, hours in user_summary.items():
    html += f"        <tr><td>{user}</td><td>{hours:.1f}</td></tr>\n"

html += f"""
        <tr style="font-weight: bold;"><td>TOTAL</td><td>{user_summary.sum():.1f}</td></tr>
    </table>
    
    <h2>📋 Estimate by Status</h2>
    <table>
        <tr><th>Status</th><th>Estimate (h)</th></tr>
"""

for status, hours in status_summary.items():
    html += f"        <tr><td>{status}</td><td>{hours:.1f}</td></tr>\n"

html += f"""
        <tr style="font-weight: bold;"><td>TOTAL</td><td>{status_summary.sum():.1f}</td></tr>
    </table>
    
    <h2>🗂️ Pivot Table: User vs Status</h2>
    {pivot.to_html(classes='dataframe', border=1)}
    
    <h2>📈 Visualizations</h2>
"""

html += fig1.to_html(full_html=False)
html += fig2.to_html(full_html=False)
html += fig3.to_html(full_html=False)

html += """
</body>
</html>
"""

with open("dashboard.html", "w", encoding="utf-8") as f:
    f.write(html)

print("\nDashboard generated: dashboard.html")
