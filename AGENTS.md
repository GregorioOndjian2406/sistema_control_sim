# AGENTS.md
This file provides guidance to Claude Code (claude.ai/code) or any other AI agent when working with code in this repository.

# Proyect Overview
This repo (sistema_control_sim) holds a simulation that is trying to show how is functioning the system control of a docker vm and it storge. The idea is that there is a control that monitor throgh differents tools.

## Tools
This system work with differents blocks.

### Measuring element:
-node_exporter(inside docker machine)
-Prometheus (in another monitoring vm)

### Controller
    Made of two parts:
    - Grafana: evaluates the alert rule every 15 s. Applies an on-off law
      with a 2 min confirmation timer: it only fires if e > 0 continuously
      for 2 min. NOT a PID.
    - Request Ansible: when Grafana fires, sends the command (u = 1) to
      Ansible. Delay of 30 s.
    The controller also notifies the administrator when the cleanup did not
    bring the usage back below the threshold, or when usage reaches the critical level (85%).

### Admin (manual loop)
    Bidirectional link with the controller.
    - Controller -> Admin: notification.
    - Admin -> Controller: change the threshold, silence the alert, or order
      a manual cleanup.
    Responds after a long delay (15-60 min).

### Process: Ansible
    Receives u = 1 and runs "docker system prune -f" on the Docker VM.
    Execution delay of 10 s to 2 min.
    Its output is the amount of space freed. It can only free RECLAIMABLE
    data (old images, stopped containers, build cache). It cannot free
    non-reclaimable data (images in use, volumes/databases, logs of running
    containers). If most of the disk is non-reclaimable, Ansible acts but
    does not correct (saturation).
    After running, it reports the new usage to the controller so it can
    decide whether to escalate to the admin.

### Disturbance summing point
    Combines the external disturbance (data written, positive) with the
    space freed by Ansible (negative). Its output is the disk usage, the
    system output:
        V(t) = V(t - dt) + disturbance-in(dt) - freed-by-ansible(dt)
        usage-pct(t) = 100 * V(t) / Capacity
    V is clamped to [0, 100 GB]. V must be tracked split into
    V-rec (reclaimable) and V-nonrec (non-reclaimable).

### Set point (theta-i)
    Maximum allowed disk usage: 80%. Constant; only the administrator can
    change it.

### Comparator
    Computes the error between the measured usage and the set point:
        e(kT) = f(kT) - theta-i
    e > 0 means the disk is above the threshold.

## Simulation Functioning
The porpose of the simulation is to show how the differents parameters variete through the time. The visualitation has to be simple.

We have to be able to set the set point, the storage of Docker VM, the amount of disturbance that turn into in more GB that enter to the VM, the amount of GB that the docker prune eliminate and the time that the system ignore the alert (in minutes) util make another alert. Olso we have to be able to see by some kind of notification or counter of the alerts.
In some point of the dashboard it has to be seeable what state we have (steady/transient)

## Disturbances

External (enter at the summing point):
- Deployments: steps (e.g. +2 GB per image); the previous image becomes
  reclaimable.
- Logs without rotation: ramp, non-reclaimable.
- Image builds: steps, reclaimable.
- Volume/database growth: ramp, non-reclaimable (saturates Ansible).
- Temporary files inside containers: steps, non-reclaimable.

Internal (failures of the loop blocks):
- Measuring element down: no feedback, system runs open loop; a "No data"
  alert notifies the admin.
- Ansible down: the controller fires but no space is freed.

# States
Transient state

Definition: starts when usage crosses 80 % and ends when the corrective action brings usage back into the nominal range.

Components (all in series)
Transient element	Loop block	Duration
Metric sampling	Measuring element (Prometheus)	up to 15 s
Rule evaluation	Comparator (Grafana)	up to 30 s
Pending period	Controller (Grafana)	30 min
Webhook delivery	Controller output	< 1 s
SSH connection + playbook start	Actuator (Ansible)	5–30 s
docker system prune -f execution	Actuator acting on the plant	seconds to a few minutes

Total transient duration: ~31–35 min.

Phases
Dead time (~31 min): from threshold crossing until the actuator starts deleting. The system measures but does not correct, so usage keeps growing at the disturbance rate.
Correction (seconds to minutes): the prune frees space at once; usage drops almost as a downward step to a level below the threshold.
Overshoot

Because usage keeps growing during the dead time, peak usage exceeds the setpoint:

peak_usage = 80 % + (growth_rate × dead_time)
Growth rate	Overshoot over 31 min	Peak usage
0.1 GB/min (normal use)	≈ 3 pp	≈ 83 %
0.3 GB/min (frequent deployments)	≈ 9 pp	≈ 89 %
0.5 GB/min (massive deployment)	≈ 15 pp	≈ 95 % → failure

With a 30 min pending period, the system only guarantees no failure if the growth rate stays below ~0.5 GB/min.

Damping

The correction phase shows no oscillation and no downward overshoot: the prune deletes what it can and stops. Classify the response as overdamped.

Steady state

After each correction, usage ramps up again under normal use until it reaches the threshold, and the cycle repeats. The resulting waveform is a sawtooth, typical of two-position control:

Slow rise (hours to days): accumulation from deployments, logs, and builds.
Sharp drop (seconds to minutes): prune execution.

The steady state is not a fixed value. It is a sustained, bounded oscillation (limit cycle) between the post-prune level and the transient peak.

Example: with 2 GB/day growth and a 62 % post-prune level, usage takes ~9 days to return to 80 %. Sawtooth period ≈ 9 days; amplitude ≈ 21 pp (62 % to 83 %).

Floor drift: over successive cycles the post-prune level tends to rise, because data the prune cannot remove (volumes, logs of running containers, images in use) accumulates. This slow upward drift of the sawtooth floor signals that the system is approaching actuator saturation.

Response parameters
Parameter	Value
Dead time	≈ 31 min (dominated by the pending period)
Total response time	≈ 31–35 min
Overshoot	Depends on growth rate; ≈ 3 pp under normal use
Damping	Overdamped: the correction does not oscillate
Steady-state oscillation	Sustained, bounded sawtooth (limit cycle)
Steady-state error	Non-zero by design: usage oscillates within the defined band
Accuracy	Usage stays below 95 % as long as growth rate < ~0.5 GB/min
Edge case: actuator saturation

If most of the usage is data the prune cannot remove, the prune runs but usage barely drops, the error stays positive, and usage keeps ramping up. Since the plant is an integrator, a sustained input of non-removable data produces unbounded growth with no correction (until the disk fills). The automatic loop loses control and only the manual loop (administrator) can restore the steady state.

# Developing

You have to use streamlit, you always have to ask for desings decitions.

The README.md may always have to be up to date. Every change that you do have to be documented there.
