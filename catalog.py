"""Default application catalogue for the Medicare Workspace.

Every URL here is the official site of the product. Desktop-only software is
marked ``local`` - a browser cannot install or launch it, so the workspace
shows an honest "needs local installation" window with the official download
page instead of pretending to launch it.
"""

ADMIN, ENGINEER = "admin", "engineer"
BOTH = (ADMIN, ENGINEER)


def _app(slug, name, desc, kind, cat, icon, color, roles, *, url=None,
         download=None, web_alt=None, install=False, system=False,
         admin_only=False, pinned=False):
    return dict(slug=slug, name=name, description=desc, kind=kind, category=cat,
                icon=icon, color=color, url=url, download_url=download,
                web_alt_url=web_alt, needs_install=int(install),
                is_system=int(system), admin_only=int(admin_only),
                pinned=int(pinned), roles=list(roles))


DEFAULT_APPS = [
    # ---- Administration (admin-only, built in) ------------------------------
    _app("control-centre", "Admin Control Centre", "Account statistics, activity and announcements",
         "builtin", "Administration", "dashboard", "#2563eb", [ADMIN], system=True, admin_only=True, pinned=True),
    _app("employees", "Employee Management", "Create, edit and manage staff accounts",
         "builtin", "Administration", "users", "#0ea5e9", [ADMIN], system=True, admin_only=True, pinned=True),
    _app("engineers", "Engineer Management", "Engineer roles, access permissions and status",
         "builtin", "Administration", "engineer", "#14b8a6", [ADMIN], system=True, admin_only=True),
    _app("departments", "Department Management", "Add, edit and remove departments",
         "builtin", "Administration", "building", "#8b5cf6", [ADMIN], system=True, admin_only=True),
    _app("app-manager", "Application Management", "Shortcuts, icons, URLs and role access",
         "builtin", "Administration", "apps", "#f59e0b", [ADMIN], system=True, admin_only=True),
    _app("audit-log", "Activity Log", "Recent administrative activity",
         "builtin", "Administration", "log", "#64748b", [ADMIN], system=True, admin_only=True),
    _app("system-settings", "System Settings", "Security and session policy",
         "builtin", "Administration", "gear", "#475569", [ADMIN], system=True, admin_only=True),

    # ---- Development ---------------------------------------------------------
    _app("vscode", "Visual Studio Code", "Code editor from Microsoft",
         "local", "Development", "vscode", "#1d8ad6", [ENGINEER], url="https://code.visualstudio.com/",
         download="https://code.visualstudio.com/download", web_alt="https://vscode.dev/", install=True, pinned=True),
    _app("pycharm", "PyCharm", "Python IDE from JetBrains",
         "local", "Development", "pycharm", "#21d789", [ENGINEER], url="https://www.jetbrains.com/pycharm/",
         download="https://www.jetbrains.com/pycharm/download/", install=True),
    _app("github", "GitHub", "Source hosting and collaboration",
         "web", "Development", "github", "#24292f", [ENGINEER], url="https://github.com/", pinned=True),
    _app("git", "Git", "Distributed version control",
         "local", "Development", "git", "#f05133", [ENGINEER], url="https://git-scm.com/",
         download="https://git-scm.com/downloads", install=True),
    _app("replit", "Replit", "Browser-based coding environment",
         "web", "Development", "replit", "#f26207", [ENGINEER], url="https://replit.com/"),
    _app("terminal", "Terminal", "Workspace command line (built in)",
         "builtin", "Development", "terminal", "#0f172a", [ENGINEER], system=True, pinned=True),
    _app("documentation", "Documentation", "Official developer documentation",
         "builtin", "Development", "book", "#6366f1", [ENGINEER], system=True),

    # ---- Communication --------------------------------------------------------
    _app("teams", "Microsoft Teams", "Chat, meetings and calls",
         "web", "Communication", "teams", "#5b5fc7", BOTH, url="https://teams.microsoft.com/", pinned=True),
    _app("zoom", "Zoom", "Video meetings (web client)",
         "web", "Communication", "video", "#2d8cff", BOTH, url="https://app.zoom.us/wc"),
    _app("outlook", "Outlook", "Email and calendar",
         "web", "Communication", "mail", "#0f78d4", BOTH, url="https://outlook.office.com/mail/", pinned=True),
    _app("meet", "Google Meet", "Video meetings",
         "web", "Communication", "meet", "#00897b", BOTH, url="https://meet.google.com/"),

    # ---- Productivity ---------------------------------------------------------
    _app("word", "Microsoft Word", "Documents (web)",
         "web", "Productivity", "word", "#185abd", BOTH, url="https://www.office.com/launch/word"),
    _app("excel", "Microsoft Excel", "Spreadsheets (web)",
         "web", "Productivity", "excel", "#107c41", BOTH, url="https://www.office.com/launch/excel"),
    _app("powerpoint", "Microsoft PowerPoint", "Presentations (web)",
         "web", "Productivity", "powerpoint", "#c43e1c", BOTH, url="https://www.office.com/launch/powerpoint"),
    _app("gdrive", "Google Drive", "Cloud file storage",
         "web", "Productivity", "drive", "#1fa463", BOTH, url="https://drive.google.com/"),
    _app("gdocs", "Google Docs", "Documents",
         "web", "Productivity", "docs", "#4285f4", BOTH, url="https://docs.google.com/document/"),
    _app("gsheets", "Google Sheets", "Spreadsheets",
         "web", "Productivity", "sheets", "#0f9d58", BOTH, url="https://docs.google.com/spreadsheets/"),
    _app("calendar", "Calendar", "Month view with today highlighted",
         "builtin", "Productivity", "calendar", "#ef4444", BOTH, system=True),
    _app("notion", "Notion", "Notes, wikis and projects",
         "web", "Productivity", "notion", "#111827", BOTH, url="https://www.notion.so/"),

    # ---- Internet and utilities ----------------------------------------------
    _app("chrome", "Google Chrome", "Web browser",
         "local", "Internet & Utilities", "chrome", "#ea4335", [ENGINEER], url="https://www.google.com/chrome/",
         download="https://www.google.com/chrome/", install=True),
    _app("edge", "Microsoft Edge", "Web browser",
         "local", "Internet & Utilities", "edge", "#0c8ce9", [ENGINEER], url="https://www.microsoft.com/edge",
         download="https://www.microsoft.com/edge/download", install=True),
    _app("firefox", "Firefox", "Web browser",
         "local", "Internet & Utilities", "firefox", "#ff7139", [ENGINEER], url="https://www.mozilla.org/firefox/",
         download="https://www.mozilla.org/firefox/new/", install=True),
    _app("calculator", "Calculator", "Standard calculator (built in)",
         "builtin", "Internet & Utilities", "calculator", "#334155", BOTH, system=True, pinned=True),
    _app("files", "File Manager", "Your personal workspace files",
         "builtin", "Internet & Utilities", "folder", "#f59e0b", BOTH, system=True, pinned=True),
    _app("profile", "My Profile", "Your Medicare staff profile",
         "builtin", "Internet & Utilities", "user", "#2563eb", BOTH, system=True),
    _app("settings", "Settings", "Theme, password and personal details",
         "builtin", "Internet & Utilities", "gear", "#64748b", BOTH, system=True),
    _app("help", "Help & Support", "Guides, shortcuts and contacts",
         "builtin", "Internet & Utilities", "help", "#0ea5e9", BOTH, system=True),
]

DEFAULT_DEPARTMENTS = [
    ("Engineering", "Core product engineering"),
    ("Software Development", "Application and platform development"),
    ("IT Support", "Internal IT and helpdesk"),
    ("Administration", "Office and company administration"),
    ("Human Resources", "People and culture"),
    ("Research and Development", "Research, prototyping and innovation"),
    ("Design", "Product and brand design"),
    ("Operations", "Business operations"),
]

DEFAULT_SETTINGS = {
    "company_name": "Medicare",
    "session_idle_minutes": "30",
    "session_max_hours": "12",
    "max_failed_logins": "5",
    "lockout_minutes": "15",
    "min_password_length": "12",
}
