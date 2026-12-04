# Proton VPN Gateway

[Proton VPN Gateway v0.2.0](https://github.com/nbsp1221/proton-vpn-gateway/releases/tag/v0.2.0) provides a web console, an app HTTP proxy, and a Tailscale exit node. Both images use the same release tag.

## Deployment

Use a Linux host with `/dev/net/tun`, Docker Engine 28 or later, and Compose 2.36 or later. The external `caddy-network` must exist. Add a site to your Caddy configuration using your console hostname:

```caddyfile
proton-vpn-gateway.example.com {
    reverse_proxy proton-vpn-gateway:8080
}
```

Create an Arcane Git Pull project named `proton-vpn-gateway`. Choose the branch to deploy, set the Compose path to `stacks/proton-vpn-gateway/compose.yaml`, and set `CONSOLE_URL` to the full HTTPS origin in the project environment. Both images are prebuilt. For a manual installation, copy `.env.example` to `.env`, set the origin, and run `docker compose up -d`.

Open the HTTPS console. Run `docker compose exec console gateway access` in the project directory (or `gateway access` in the console container) to get the administrator token. Sign in to Proton and Tailscale. Approve the advertised exit node once in Tailscale Machines, then select it on a client.

## Network access

Caddy forwards HTTPS to the console on port 8080. The app proxy starts disabled. Once enabled, any container on `caddy-network` can explicitly use `http://proton-vpn-gateway:8888` without a proxy password. That traffic uses the configured VPN or direct route. The host proxy binding defaults to `127.0.0.1:8888`. The console still requires its administrator token.

Only the console joins `caddy-network`. The Tailscale container keeps its own internet connection and reaches the gateway over the dedicated transit network.

## Verification and updates

Open the console through Caddy, unlock it, and connect to the desired VPN country. Enable the app proxy and run `curl --proxy http://127.0.0.1:8888 https://api.ipify.org` on the Docker host. Compare the result with the console's observed IPv4 address. Select the exit node on another device and repeat the IP check there.

Keep the same Arcane project when switching branches or updating releases. Its named volumes hold the administrator token, Proton session and policy, and Tailscale node identity. See the [upstream operations guide](https://github.com/nbsp1221/proton-vpn-gateway/blob/v0.2.0/README.md) for the routing and recovery behavior.
