# splunk-downloader

A little script to help download Splunk installers. You really should agree to the download terms if you're going to use this, just sayin'.

```text
Usage: splunk-downloader [OPTIONS] {enterprise|forwarder}

  Application needs to be either forwarder or enterprise.

Options:
  --cached                        Use a locally cached version of the source
                                  data.
  -a, --arch TEXT                 CPU Architecture filter - based on filename
                                  which is messy
  -d, --debug                     Enable debug mode
  -D, --download                  Prompt to download to the local directory
  -v, --version TEXT              Version to match, is used as a <version>*
                                  wildcard, if not included will list them
                                  all.
  -o, --os [windows|linux|solaris|osx|freebsd|aix]
                                  OS string to match, valid options for
                                  Enterprise: (linux|windows|osx), Forwarder:
                                  (windows|linux|solaris|osx|freebsd|aix)
  -t, --type [deb|dmg|msi|p5p|pkg.Z|rpm|tgz|txz|tar.Z|zip]
                                  Package type to match.
  -l, --latest                    Show only the latest version for any given
                                  os/package/arch combination.
  --help                          Show this message and exit.
```

## Download listing failures

The current and previous releases pages are fetched independently. If one fails
(for example, HTTP 403), available matches are still printed with a warning on
stderr, but the command exits 1 because the results may be incomplete. If
LiveHybrid is explicitly enabled and successfully fetched, unavailable official
listings do not force a nonzero exit. If no listing can be fetched, or no
matches are found with incomplete listings, the command reports a clear error.

To specify a custom HTTP User-Agent, use `--user-agent 'your-client/1.0'` or
set `SPLUNK_DOWNLOADER_USER_AGENT`. The default remains the downloader's
own versioned user agent. This is not a guarantee that Splunk's server will
accept the request.

`--include-livehybrid` explicitly includes the community-maintained listing
of official download URLs; it is not enabled automatically.

Installer download request failures also exit 1 with a concise error rather
than a Python traceback.

Add `--verbose` to report LiveHybrid verification-file availability for matching
packages on stderr when `--include-livehybrid` is enabled. URLs on stdout are
unchanged. Metadata is reported as available, not listed, or unknown; it does
not verify the downloaded file or automatically fetch verification files.
