# Reach the fleet

Check [fleet transport](../modules/fleet-transport.nix), [NAS routing](../hosts/nas/tailscale.nix) and [builder policy](../hosts/nas/nix-builds.nix). Compare `tailscale status`, routes, DNS and ordinary OpenSSH from the affected endpoints. Keep strict host key checks. Do not copy a node identity or forward the NAS agent's credentials.

- NAS advertises the house subnet and exit route. Preserve its resolver and forwarding rules.
- The Zenbook accepts subnet routes. The coordinator keeps an independent recovery path. Preserve its login and direct Internet route.
- The dormant worker is outside the tailnet. Never use it as a fallback.

For enrollment, reuse each node's own persistent state. Use interactive enrollment and the official admin console. Verify node identity, key expiry disabled and approved advertised routes there. A missing expiry field in the CLI is insufficient. Check `fleet-agent-transport` and `strix-reachability`. For a recovery window, keep an independent SSH path open until the replacement path works.
