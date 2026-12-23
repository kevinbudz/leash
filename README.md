<p align="center">
  <img src="assets/leash.svg" alt="leash" width="460">
</p>

<div align="center"> 
  
---

<b>leash</b> is a claude code config that delegates work to haiku<br>
sub-agents with instructions & hooks that inform them of<br>
their context window, steers them towards finishing tasks,<br>
and wraps up before reaching their long-context threshold.<br>

when haiku 5.5 reaches 100k context, its api rates jump by<br>
5x for the whole request. cached tokens also count towards<br>
the threshold. as shown below...

| prompt size | input | output |
| :---: | :---: | :---: |
| up to 100k | $0.10 | $0.50 |
| over 100k | $0.50 | $2.50 |

<sub>api prices per million tokens.</sub>

</div>

## how it works

opus plans the work & hands it to a haiku sub-agent in small briefs.
hooks then message the sub-agent as its context fills up:

| context | what it's told |
| :---: | --- |
| 65k | stop exploring & start the main work |
| 80k | finish the current piece, then report what's left |
| over 100k | start nothing new, wrap up & report |

if it hasn't written its changes by 80k, it's told to write them anyway.
quitting early usually costs more in opus turns than going a little
over 100k.

large reads, searches & bash logs are also trimmed from 75k. none of
this is a hard cap, so one large result can still push it past 100k.

## installation

requires bash, python 3.8+ & claude code 2.1.296+ on macos/linux.

```sh
git clone https://github.com/kevinbudz/leash.git
cd leash
./install.sh
./leash doctor   # check the installation
```

there are two ways to install, both into `~/.claude`. any files that get
replaced are backed up first.

| command | what it installs |
| --- | --- |
| `./install.sh` | the sub-agents, their hooks & the leash cli |
| `./install.sh --full` | all of the above, plus my personal settings & `CLAUDE.md` |

the default leaves your own settings & `CLAUDE.md` alone. `--full`
adds the instructions that tell opus when to delegate. add `--dry-run` to
either one to preview the changes first.

<sub>see the [setup guide](docs/setup.md) for the exact limits, cloud sessions & how costs are estimated.</sub>
