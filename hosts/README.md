# Host overrides

Each `<hostname>/<stack>/compose.override.yaml` adds the devices and service configuration for that host to the corresponding `stacks/<stack>/compose.yaml`. A host without an override uses the base stack. Keep credentials in Arcane Secrets.

For Beszel, use the directory name to select the [override in the existing Pull sync](../stacks/beszel-agent/README.md#hardware-overrides). Paths for additional disks must exist on the host before deployment.
