# Falls and topples: let-go items, bodies falling over, chain reactions

Rigid motion under gravity in the stage plane (stage px, y down). Two motions share one model (`an/stage/rigid.py`): a **drop** (`release`, see `holding-things.md`) and a **topple** (a body turning about its foot). Neither eases into its rest pose: things accelerate and stop when they hit.

## Gravity that reads as weight

The default is 980 px/s² (9.8 m/s² at 100 px per metre). Say the scale once and the falls derive their pull from it (`9.8 × px per metre`): a figure H px tall standing for a person of about 1.7 m is `H / 1.7` px to a metre (400 px: about 235, a pull of about 2300). It does not change the puppet's solve, so the limbs do not start to swing:

```yaml
# in the scene's meta: every shot's falls
px_per_metre: 235
```

```yaml
# or one shot's: its own scale, or a pull for falls alone
solve: {ground: 502, px_per_metre: 235}
solve: {ground: 502, fall_gravity: down 2200}
```

Order for a fall: the shot's `fall_gravity`, its `gravity`, its `px_per_metre`, the scene's `px_per_metre`, the style pack's gravity, else 980. `gravity` (unlike `fall_gravity`) also turns the puppet dynamic unless `mode: pose`; a bare `down` is 980, so say a number or the scale.

## A let-go item

```yaml
- {kind: release, item: musket, at: 8.8}                      # falls straight down, lands on its nearest side
- {kind: release, item: musket, at: 8.8, onto: ground@-650}   # nudged to come to rest centred on x -650
- {kind: release, item: musket, at: 8.8, arc: 60}             # thrown up 60 px first (a toss)
```

It falls from where the hand lets go, spinning at a steady rate, touches the floor with one end, tips onto its side about that end, rocks a little (`bounce`, 0.15 by default; 0 lands dead) and rests on the side of its ink nearest to how it fell, with the mirror it was carried with (a rigid body does not turn itself over in the air). `rotation:` forces the rest angle (it then spins in the air to reach it): leave it out unless the art must lie one way up. A long item carried low by a short arm is already through the floor line when it is let go; it then falls over its low end and lies in front of the line, and `an validate` warns: lift the arm before the release, quickly and higher than the fall is long (`{kind: tween, target: stu/arm_l, property: rotation, to: 1.8, duration: 0.2, start: 8.5}`, release at 8.7, at the top of the lift; lower it after). A slow lift (0.3 s) that raises the item about as far as it then falls reads as a bob, the "floats up and down" this replaced.

A throw: swing the arm with `easing: ease_in` into the release, so the hand is still moving when it lets go (an eased-out swing stops the hand and the item pops up off it). A toss *down* (a rejected musket flung to the floor) has no `arc`: `arc: 60` lifts it 60 px first, which reads as floating.

## A body falling over: `topple`

```yaml
- {kind: topple, id: cam_falls, body: cam, toward: right, push: 1.3, start: 1.0}
- {kind: topple, id: nap_falls, body: nap, toward: right, after: cam_falls, point: 'sabre@0.03,0.02', until: 'world@407,211'}
```

| field | means | default |
|---|---|---|
| `body` | the entity that falls, as one rigid piece, with everything a part of it holds (a sabre in a figurine's hand) | |
| `toward` | `left` or `right`: it turns about its lowest point on that side | right |
| `push` | rad/s it starts with (a kick, a trip) | 0.6 |
| `start` | when it starts (shot seconds) | |
| `id` | its name, for another topple's `after` | |
| `after` | the topple whose body knocks this one: it starts at the instant they first touch, turning at `knock` × the knocker's speed there over its own height | |
| `knock` | that share | 0.6 |
| `point`, `until` | a point of the body or of an item it holds (`path@u,v`, fractions of that node's drawing, 0,0 its top left; or `path@<bone>`, a bone or landmark of its rig), and where it stops (`path@u,v` or `path@<bone>` of another body, e.g. `han/head@eye_unpatched`, or `world@x,y`): the fall stops there and stays (stuck). On a rig with several root parts name the part a landmark is on (`han/head@…`, not `han@…`) | it falls until another point of it reaches its floor |
| `bounce` | restitution when it hits its floor | 0.15 |

Quote a `@u,v` point in a flow mapping (`point: 'sabre@0.03,0.02'`): unquoted, YAML reads the comma as the end of the entry.

It lands on the floor it stands on (its own foot line, so a camera standing farther back lies farther back). Nothing is cheated, so the compile refuses, with the fix, when:

- the push cannot tip it over its foot: `'cam' rocks back onto its feet ... Give it push: at least 1.06`;
- the knocker never reaches it: `'cam_falls''s 'cam' never touches 'nap' as it falls (it comes within 183 px): move 'nap' into its path`;
- the point's circle about the foot misses the target: `'sabre@0.03,0.02' passes 23 px beyond 'world@407,211' ... Move 'nap' about 30 px to the left`.

Read `meta.extensions.topple` in the compiled shot (`topples`: pivot, final angle, what it carried; `events`: `topple`, `hit` (on whom), `land`, `pin`, `bounce`, `rest`), and time sounds by them: `{sound: crash, at: {when: cam, event: land}}`, `{sound: clink, at: {when: nap, event: pin}}`.

Actions can be timed by an event too, so a state change lands on the frame of a physical one and follows it when the chain changes (`knock` retimed, a body moved): `at:` on a `set` or a `release`, `start:` on a `tween`, each `{when: <item>, event: <name>, [nth], [offset]}`:

```yaml
- {kind: set, target: han/head, property: eye, value: gouged, at: {when: nap, event: pin}}
- {kind: tween, target: han/head, property: x, to: 4, duration: 0.3, start: {when: nap, event: pin, offset: 0.1}}
```

Only a top-level action can be timed this way. The shot is compiled without those actions to read the events, so an anchored action cannot cause the event it waits for: a `release` of the item whose `land` it names is refused, as is an event that never happens (`an validate` says which: the `action_event` check).

**A trip** is the character's performance, authored: a walk that ends at the leg, a short `tween` of its `rotation` forward and back (or a stumble preset), and the topple of what it caught started at that instant with a `push`.

## Not built yet

- A character toppling as a body (its rig has joints; a trip is authored).
- Sliding and friction: a landing stops where it touches.
- A body coming to rest ON another (the knocker falls on to its own floor, passing where the struck body stood); a release onto a surface or another body.
- Several contacts at once, rolling, and anything in depth (the world layer's `reframe motion: ballistic` is the 3D flight).
