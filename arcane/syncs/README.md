# Arcane Git Pull syncs

Store one JSON file per Arcane environment. The file maps projects to their branch and Compose path in this repository. Compose definitions live in [stacks/](../../stacks/), and Arcane handles application updates.

Use [example.json](example.json) to import **new projects with a single Compose file**. Replace the sample stack path and repository name, register the repository with read-only access, and select the target Agent in [Arcane's import dialog](https://getarcane.app/docs/docker/git-sync#import-multiple-syncs-from-json). Import can run the first pull even with automatic sync off. For an existing project, follow [Adopt an existing stack](../../stacks/arcane/README.md#adopt-an-existing-stack).

For a stack with a local build context or other repository-relative files, set `"syncDirectory": true` in its sync entry. For example, [Bifrost](../../stacks/bifrost/) needs its Dockerfile and patches copied with the Compose file.

For hardware-specific Beszel projects, use the Pull sync editor. Arcane 3.1.1 JSON import omits the override path and the existing project ID. Follow [Hardware overrides](../../stacks/beszel-agent/README.md#hardware-overrides) to create a project or edit its existing sync with both Compose paths.

Keep credentials and service environment files outside Git. Bootstrap [Arcane Manager](../../stacks/arcane/README.md#install) with Compose and each remote [Arcane Agent](../../stacks/arcane-agent/README.md#install) with its dedicated pyinfra task.
