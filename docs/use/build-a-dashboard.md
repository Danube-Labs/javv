# Build a dashboard

<video controls preload="metadata" width="100%" src="videos/build-a-dashboard.mp4"></video>

A dashboard puts panels of Overview, Contributors and Scanner status on one page. Each panel
shows the data of the cluster that you select at the top of the page. A dashboard can also save a
cluster. It then selects that cluster each time it opens.

!!! tip "For AI agents"
    An agent can read the dashboards with the tools `list_dashboards` and `get_dashboard`. No MCP
    token can make or change a dashboard.

## Prerequisites

- A role that allows dashboards: `triager`, `security_lead` or `admin`
  ([What your role lets you do](index.md#what-your-role-lets-you-do)).

## Make a dashboard

1. Open Dashboards from the side menu.
2. Select New dashboard.
3. Type a name. The description is optional.
4. Select who can see the dashboard: Only me, Everyone or Some roles. With Some roles, select one
   role or more.
5. Select the scanner that the dashboard opens with.
6. In Data from cluster, select the cluster that the dashboard opens with. To use the cluster that
   the top bar shows, keep The cluster of the top bar.
7. Select Create. The dashboard opens in edit mode, with no panels.

## Change the cluster

Select the cluster button next to the scanner switch, then select a cluster. All the panels show
the data of that cluster, and the top bar changes to it too.

This does not change the dashboard. The next time the dashboard opens, it selects its saved cluster
again.

If JAVV does not list the saved cluster, the dashboard opens on the cluster of the top bar.

## Add and move panels

1. Select Add panel. The catalog shows the panels in groups.
2. Select a panel. The preview shows the panel with the data of the selected cluster.
3. Set the width of the panel. Some panels also have a height or a scanner to set.
4. Select Add panel. The panel goes under the other panels.
5. To move a panel, drag its Move tab with the mouse. A dashed box shows where the panel goes.
   You cannot move a panel with the keyboard.
6. To change a panel, select Settings on the panel. To delete a panel, select the bin icon on it.
7. Select Save changes. Discard puts back the dashboard as it was at the last save.

A dashboard has at most 24 panels.

## Filter a panel

Eight panels can count only some findings: Findings summary, Package type, Findings by namespace,
Riskiest images, Top components, Top vulnerabilities, New findings and Triage progress.

Riskiest images with filters shows at most 100 images. A row opens the page of the image. That
page does not use the filters of the panel.

Top vulnerabilities shows at most 100 vulnerabilities, with the most findings first. A row opens
Findings with the vulnerability and the filters of the panel. Top vulnerabilities shows only the
time now, as Top components does.

New findings shows the findings first seen in each day or hour of the time range, by severity. At a
past time, it shows the days of the range that ends at that time. Select a bar to see the app as
it was at the end of that day or hour.

Scan ingest can count only some images. Its Filters list has Namespace, Image, Tag, No tag and
Digest, because a scan record holds only these. Open in Findings on this panel opens Findings
with its filters. The Scan ingest strip of Findings shows the same scans when the panel shows all
scanners or a pinned scanner.

Scan ingest follows the scanner switch of the dashboard, or the scanner of its Scanner setting.
The panel shows the time of the last scan of the whole cluster. It shows this time only for the
time now, with all scanners and with no filters.

1. Open the dashboard, then select Edit dashboard.
2. On the panel, select Settings.
3. In Filters, select Add filter. Select a field, then select or type one value or more. To leave
   out the values, select is not.
4. Select Apply, then select Save changes.

A panel with filters shows 1 filter or a number of filters over its top right corner. Select it to
see the filters. Open in Findings opens the Findings page with the filters of the panel. A panel
with a pinned scanner opens Findings on that scanner. A panel that follows the dashboard switch
opens Findings on all scanners.

- The list has no Scanner filter. Use the Scanner setting of the panel.
- Triage progress shows each state, so its list has no State filter.
- New findings counts only the findings first seen in the time range, so its list has no New in
  range. On this panel, Open in Findings shows all the findings that match the filters of the
  panel, not only the new findings. To see only the new findings, add New in range on Findings.
- New in range counts the findings first seen in the time range at the top of the page.

To clear the filters of a panel, select Clear all in Filters. Then select Apply and Save changes.

Triage activity can count only some changes. Its Filters list has Action and User. Action shows
only the triage actions, because the panel counts only these. The numbers in the list count all
the changes up to the end of the time range, also the changes before the range.

Select the filter button of the panel, then select Open in Audit log. The Audit log page shows the
changes with the same filters. Its table shows all the changes up to the end of the time range,
also the changes before the range.

## Change the name or the sharing

1. Open the dashboard, then select Edit dashboard.
2. Select Name and sharing. Change the fields, then select Apply.
3. Select Save changes.

The same window has the scanner and the cluster that the dashboard opens with.

Only the owner of a dashboard and an admin can change it. An admin can see each dashboard.

## Delete a dashboard

1. Open the dashboard, then select Edit dashboard.
2. Select Delete, then select Delete dashboard. The data of the panels stays. The audit log keeps
   a copy of the dashboard.

## Copy dashboards to a different JAVV

The other JAVV must have the same release as this JAVV, or a later one.

1. On the Dashboards page, select Export all. On the page of one dashboard, select Export.
2. On the other JAVV, open Dashboards and select Import. Select the file.
3. Select Keep the IDs, or Make copies. You are the owner of each dashboard that the import
   makes.

If a dashboard in the file names a role that the other JAVV does not have, the import
does not make that dashboard. The result of the import shows the line.
