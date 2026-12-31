# Perfect Store chat

Run the app from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m streamlit run gui/app.py
```

Open http://localhost:8501. In **Data source**, select an inbox dataset and optionally a row sample before sending the first prompt. The default is the entire Market_Master_File.csv. Start a new chat to change datasets.

- **Segment my stores** runs data quality, prioritization and clustering. The reply includes the outlet breakdown, radar charts, slide preview and downloadable reports.
- **Generate MSL for these segments** joins the saved outlet CSV with the SKU file configured in config/config.json. In a fresh chat it runs the segmentation prerequisites first.
- **Run the full pipeline** also generates the space allocation workbook.
- **Show the radar charts** displays the conversation’s saved results. Questions such as **Which segment has the highest VPO?** go to the configured Copilot with the latest run summary.

The prompt router recognizes common phrases for those actions. The selected source and pipeline settings determine the data and clustering parameters. **Run details** shows live logs. **Stop run** requests cancellation at the next pipeline stage boundary.

**Recent chats** reads local conversations from logs/chats. Everyone using the same local server shares this history. Reports stay in outputs, and **Report library** also lists runs made before chat history was introduced. Slide previews approximate the generated deck layout. Download the PowerPoint for the original formatting.
