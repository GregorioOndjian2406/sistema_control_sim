SIMULATION CONTEXT: DISK SPACE CONTROL FOR A DOCKER VIRTUAL MACHINE
====================================================================


1. SYSTEM OVERVIEW
------------------

Closed-loop control system with negative feedback that keeps the disk usage
of a Docker VM below a set point of 80%. The disk fills up with normal use
(new images, stopped containers, build cache, logs). If it reaches 100%, the
service goes down.

Two loops:

- Automatic loop: the disk usage is measured, compared to the threshold
  and, if exceeded, Ansible runs a cleanup ("docker system prune -f").
- Manual loop: the controller notifies an administrator, who can act on
  the controller.


2. BLOCK DIAGRAM (signal path)
------------------------------

    theta-i = 80%
         |
         v
    [Comparator] --e--> [Controller: Grafana + Request Ansible] --u--> [Process: Ansible]
         ^                        ^        |                                 |
         |                        |        v                                 v (space freed)
         |                    [Admin - manual loop]          Disturbance --> [Summing point] --> disk usage (output)
         |                                                                                           |
         +------------- [Measuring element: Prometheus (mon) <- node-exporter (Docker VM)] <---------+


3. BLOCKS
---------

3.1 Set point (theta-i)
    Maximum allowed disk usage: 80%. Constant; only the administrator can
    change it.

3.2 Comparator
    Computes the error between the measured usage and the set point:
        e(kT) = f(kT) - theta-i
    e > 0 means the disk is above the threshold.

3.3 Controller
    Made of two parts:
    - Grafana: evaluates the alert rule every 15 s. Applies an on-off law
      with a 2 min confirmation timer: it only fires if e > 0 continuously
      for 2 min. NOT a PID.
    - Request Ansible: when Grafana fires, sends the command (u = 1) to
      Ansible. Delay of 30 s.
    The controller also notifies the administrator when the cleanup did not
    bring the usage back below the threshold, or when usage reaches 95%.

3.4 Admin (manual loop)
    Bidirectional link with the controller.
    - Controller -> Admin: notification.
    - Admin -> Controller: change the threshold, silence the alert, or order
      a manual cleanup.
    Responds after a long delay (15-60 min).

3.5 Process: Ansible
    Receives u = 1 and runs "docker system prune -f" on the Docker VM.
    Execution delay of 10 s to 2 min.
    Its output is the amount of space freed. It can only free RECLAIMABLE
    data (old images, stopped containers, build cache). It cannot free
    non-reclaimable data (images in use, volumes/databases, logs of running
    containers). If most of the disk is non-reclaimable, Ansible acts but
    does not correct (saturation).
    After running, it reports the new usage to the controller so it can
    decide whether to escalate to the admin.

3.6 Disturbance summing point
    Combines the external disturbance (data written, positive) with the
    space freed by Ansible (negative). Its output is the disk usage, the
    system output:
        V(t) = V(t - dt) + disturbance-in(dt) - freed-by-ansible(dt)
        usage-pct(t) = 100 * V(t) / Capacity
    V is clamped to [0, 100 GB]. V must be tracked split into
    V-rec (reclaimable) and V-nonrec (non-reclaimable).

3.7 Measuring element
    - node-exporter (inside the Docker VM): reads the real disk usage.
    - Prometheus (monitoring VM): samples node-exporter every 15 s and
      feeds the comparator. Between samples, the controller does not see
      changes.


4. SIGNALS
----------

theta-i      set point, 80%
f(kT)        measured usage at sample k (T = 15 s)
e(kT)        error = f(kT) - theta-i
u(kT)        control signal, 1 = run prune, 0 = idle
d(t)         external disturbance (GB written)
usage-pct(t) system output (disk usage %)


5. CONTROL LOGIC
----------------

5.1 Controller (on-off with timer)

    every 15 s:
        if e > 0:
            if state == NORMAL:  state = PENDING; t-start = t
            if state == PENDING and t - t-start >= 2 min:
                state = FIRING; u = 1
        else:
            state = NORMAL; u = 0

5.2 Process and escalation

    on u = 1 (after 30 s request delay + execution delay):
        V-rec = V-rec * (1 - efficiency)
        if usage-pct > theta-i: controller notifies admin

5.3 Anti-chattering

    Do not run the prune again before the repeat interval (4 h).
    On the second consecutive failed prune, escalate to the admin.


6. OPERATING ZONES
------------------

< 70%                 Normal: no action
70% to 80%            Observation: no automatic action
> 80% for 2 min       Automatic actuation: prune + verification
> 80% after prune     Escalation to admin
>= 95%                Critical: immediate notification to admin
100%                  Service outage


7. PARAMETERS (all editable)
----------------------------

Disk capacity ................ 100 GB
Threshold theta-i ............ 80%
Observation threshold ........ 70%
Critical threshold ........... 95%
Sampling / evaluation period . 15 s
Confirmation (pending) ....... 2 min
Request Ansible delay ........ 30 s
Ansible execution delay ...... 10 s to 2 min
Repeat interval .............. 4 h
Admin delay .................. 15 to 60 min
Initial usage ................ 60%


8. DISTURBANCES
---------------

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


9. EXPECTED BEHAVIOR
--------------------

- Dead time of about 3-4 min between crossing 80% and the disk dropping.
- Drop after the prune is almost a step, with no overshoot.
- Steady state: bounded sawtooth between the post-prune level and 80%.
- With a 20 GB margin, the system tolerates up to about 5 GB/min of growth
  without reaching 100%.
- If non-reclaimable data exceeds 80%, Ansible saturates and only the
  manual loop can stabilize the system.


10. SCENARIOS
-------------

1. Normal operation: periodic deployments and moderate logs (sawtooth).
2. Momentary spike above 80% for less than 2 min: no actuation.
3. Burst of deployments: measure maximum usage during the dead time.
4. Ansible saturation: growing database, escalation, no chattering.
5. Very fast growth (> 5 GB/min): reaches 95% / 100%.
6. Measuring element down: open loop and "No data" alert.
7. Ansible down: controller fires with no effect.


11. OUTPUTS
-----------

- Real vs. measured usage over time, with lines at 70 / 80 / 95%.
- Markers for alert fired, Ansible executed and escalation to admin.
- Control signal u(t).
- Event log with timestamps.
- Metrics: maximum usage, time above 80%, number of prunes, number of
  escalations, measured dead time, number of outages.


Built 

You have to use streamlit, you always have to ask for desings decitions.

The README.md may always have to be up to date. Every change that you do have to be documented there.
