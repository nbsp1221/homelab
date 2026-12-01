# Arcane Git Pull syncs

Store one JSON file per Arcane environment. The file maps projects to their branch and Compose path in this repository. Compose definitions live in [stacks/](../../stacks/), and Arcane handles application updates.

Use [example.json](example.json) to import **new projects**. Replace the sample stack path and repository name, register the repository with read-only access, and select the target Agent in [Arcane's import dialog](https://getarcane.app/docs/docker/git-sync#import-multiple-syncs-from-json). Import can run the first pull even with automatic sync off. For an existing project, follow [Adopt an existing stack](../../stacks/arcane/README.md#adopt-an-existing-stack).

For a stack with a local build context or other repository-relative files, set `"syncDirectory": true` in its sync entry. For example, [Bifrost](../../stacks/bifrost/) needs its Dockerfile and patches copied with the Compose file.

For a hardware-specific Beszel project, set the base path and **Compose Override File** together in the Pull sync editor. Select the matching [host override](../../hosts/), supply the sync variables, and leave **Sync Files** off. Arcane 3.1.1 JSON import omits both the override path and the existing project ID. If you imported a new project, keep it stopped with automatic sync and redeployment off, save the missing settings and run **Sync from Git**. Verify its files before deploying.

Keep credentials and service environment files outside Git. Bootstrap [Arcane Manager](../../stacks/arcane/README.md#install) with Compose and each remote [Arcane Agent](../../stacks/arcane-agent/README.md#install) with its dedicated pyinfra task.
