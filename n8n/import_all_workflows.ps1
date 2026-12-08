# Import/Update tat ca workflow CreatorOS (Module 1: WF-01..WF-06 + Module 2: WF-P01..WF-P05) vao n8n
$ErrorActionPreference = "Stop"

$files = @(
    "WF-01_news_collection.json",
    "WF-02_research_agent.json",
    "WF-03_content_agent.json",
    "WF-04_media_production.json",
    "WF-05_review_approval.json",
    "WF-06_social_publishing.json",
    "WF-P01_topic_researcher.json",
    "WF-P02_scriptwriter.json",
    "WF-P03_voice_alignment.json",
    "WF-P04_visual_director.json",
    "WF-P05_auto_editor.json"
)

foreach ($f in $files) {
    Write-Host "Importing $f ..." -ForegroundColor Cyan
    docker exec creatoros-n8n n8n import:workflow --input="/workflows/$f"
}

Write-Host "`nDone! Da import ca 11 workflow (Module 1 + Module 2) vao n8n (http://localhost:5678)." -ForegroundColor Green
