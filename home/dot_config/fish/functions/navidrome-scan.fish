function navidrome-scan --description "Trigger a Navidrome library rescan and watch it finish"
    # Run this after a beets pass. It is the ONLY thing that reindexes the
    # library now: hosts/nas/media.nix sets Scanner.Schedule = "0" and
    # Scanner.ScanOnStartup = false, because ~34k tracks that change about
    # once a year do not justify re-walking a parked HDD on every service
    # start. Nothing rescans unless asked.
    #
    # --full rescans every file regardless of mtime, which is what a beets run
    # that rewrote tags in place actually needs; the default quick scan keys off
    # modification time and can miss tag-only edits.
    set -l full false
    if contains -- --full $argv
        set full true
    end

    set -l creds /run/agenix/navidrome-credentials
    if not test -r $creds
        echo "navidrome-scan: $creds unreadable (NAS only)" >&2
        return 1
    end
    set -l user (grep '^NAVIDROME_USER=' $creds | string replace 'NAVIDROME_USER=' '')
    set -l pass (grep '^NAVIDROME_PASSWORD=' $creds | string replace 'NAVIDROME_PASSWORD=' '')

    # The NAS serves Navidrome itself and is the only host holding the
    # credentials; `nas` resolves there (its loopback pin) and on the client
    # (10.42.0.1, through the tailnet subnet route when roaming).
    set -l url $NAVIDROME_URL
    test -n "$url"; or set url http://nas:4533
    set -l request --silent --show-error --fail-with-body --max-time 120 --get \
        --data-urlencode "u=$user" --data-urlencode "p=$pass" \
        --data-urlencode v=1.16.1 --data-urlencode c=navidrome-scan --data-urlencode f=json

    # First contact wakes the sleeping NAS service (socket-activated); the HDD may
    # also have to spin up, so allow a generous timeout here.
    echo "Requesting"(test $full = true; and echo " full"; or echo " quick")" scan on $url ..."
    set -l json (curl $request --data-urlencode "fullScan=$full" "$url/rest/startScan"); or begin
        echo "navidrome-scan: could not reach Navidrome at $url" >&2
        return 1
    end
    # Subsonic reports API errors in JSON even when HTTP succeeds.
    printf '%s\n' "$json" | jq -e '."subsonic-response".status == "ok"' >/dev/null; or begin
        echo "navidrome-scan: Navidrome did not accept the scan request" >&2
        return 1
    end

    while true
        set json (curl $request "$url/rest/getScanStatus"); or begin
            echo "navidrome-scan: could not retrieve scan status from $url" >&2
            return 1
        end
        set -l scan_status (printf '%s\n' "$json" | jq -er '
            ."subsonic-response" | select(.status == "ok") | .scanStatus
            | select((.scanning | type) == "boolean" and (.count | type) == "number")
            | select(.count >= 0 and .count == (.count | floor))
            | select(.scanning or (.error // "") == "")
            | .scanning, .count
        '); or begin
            echo "navidrome-scan: Navidrome returned invalid or failed scan status" >&2
            return 1
        end
        if test "$scan_status[1]" = false
            echo "Scan complete — $scan_status[2] tracks indexed."
            return 0
        end
        echo -n "  scanning... $scan_status[2] tracks so far\r"
        sleep 5
    end
end
