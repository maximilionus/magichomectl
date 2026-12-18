# magichomectl

Control Magic Home / LEDEN Wi-Fi LED controllers over the local network.
Pure Python sockets, no vendor libraries or dependencies.

## Usage

```
magichomectl <target> [command]
```

`<target>` is a device name, MAC address, or IP address.

| Command | Description |
|---|---|
| `scan [subnet]` | Discover devices via UDP broadcast; with a subnet (e.g. `192.168.1`), also probe the whole range on TCP 5577 |
| `list` | Show registered devices |
| `rename <name>` | Assign a friendly name to a device |
| `on` / `off` | Power |
| `red green blue white random` | Preset colors |
| `<color>` | Set color: `ff00aa`, `255,0,170`, or a name (`red`, `cyan`, ...) |
| `query` | Show device state |

Discovered devices are stored in `~/.local/state/magichomectl/devices.json`.

## Install

```
./make.sh            # install as `magichomectl` in ~/.local/bin
./make.sh uninstall  # remove
```

## AI usage

AI-assisted project (main script, README, build scripts). Protocol reverse-engineered from jangxx/node-magichome and MoonLiightz/magic-home.

## License

MIT - see [LICENSE](LICENSE).