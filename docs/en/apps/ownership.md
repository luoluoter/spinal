# Personal and official apps

> Make a personal copy of the official monthly calendar, add shift reminders and show me a preview. Leave the device unchanged.

<PathSketch :steps="[
  ['app', 'Official source', 'Read the original'],
  ['pc', 'Personal project', 'Edit your copy'],
  ['chip', 'Device', 'Check the slot']
]" />

**You can keep both projects.** Installing one can replace the other if they target the same hardware slot. Ask the agent to show the current and proposed versions, publisher and target slot before installing.

## Create a personal copy

Run these commands from a full checkout or a clean, extracted source ZIP.

```sh
python3 spinal-cord/runtime/app_projects.py new my-calendar --from ee05-calendar --name "My calendar"
python3 spinal-cord/runtime/app_projects.py path my-calendar
python3 spinal-cord/runtime/app_projects.py status my-calendar
```

The copy lives under `app-projects/` in your private profile. The `status` command compares the original snapshot with the official source in your current checkout. It works offline and leaves your changes intact. Use an encrypted profile backup when moving your personal code and project metadata.

## Find and distribute apps

| Ask the agent for | MCP tool |
| --- | --- |
| Personal and official source projects | `app_project_list` |
| Packages stored locally | `app_library_list` |
| Published versions from configured signed catalogs | `app_release_list` |

To contribute an official app, add the reviewed source under `apps/<id>/` and register it in `apps/projects.json`. Document compatible boards and slots. Publishing a signed package is a separate step. Keep the signing key private.

[Build an on-device app](../contribute/elf) · [Full guide in Chinese](/apps/ownership)
