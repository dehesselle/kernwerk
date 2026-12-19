# kernwerk

`kernwerk` is an unofficial command-line tool for [Gcore](https://gcore.com) cloud
instances, Linux and Windows. Commands follow the pattern
`kernwerk RESOURCE VERB`, with a context per account or project.

It covers instances and what they need: images, flavors, SSH keys, volumes, snapshots,
networks, floating IPs and security groups. It also shows prices before it creates
something, the account balance and what was spent.

## Install and use

Requirements are Python 3.12+ and OpenSSH.

```sh
uv tool install kernwerk
kernwerk context create work                  # asks for an API token
kernwerk region list
kernwerk context set --region frankfurt-2

kernwerk ssh-key create me --public-key-file ~/.ssh/id_ed25519.pub
kernwerk image list --os linux
kernwerk flavor list --os linux
kernwerk instance create web --image ubuntu-24.04-x64 --flavor g3a-standard-2-4 \
  --ssh-key me --wait-ssh
kernwerk instance ssh web
kernwerk instance delete web
```

Windows works the same way, with a Windows image and a Windows flavor (`g3aw-...`).
`--ssh-key` then sets up OpenSSH on the instance.

A stopped instance still costs money for its volumes and IP addresses. Only deleting it
ends that.

## Documentation

- [docs/MANUAL.md](docs/MANUAL.md): contexts, every command, Windows, costs and scripting.
- [docs/DESIGN.md](docs/DESIGN.md): architecture and core principles.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): setup, tests, releases and live checks.
- [docs/gcore-api.md](docs/gcore-api.md): how Gcore's API and prices behave, what was
  observed and what is only documented.

## AI disclosure

Substantial parts of this code were generated with Opus 5.x. Generated code was tested,
but not every line was reviewed in detail.

## License

[0BSD](LICENSE). kernwerk is not affiliated with Gcore.
