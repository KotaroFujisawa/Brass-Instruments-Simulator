"""Two independently moving lips coupled to the same bore reflection filter."""

from trumpet import RHO, njit, np

LOWER_FREE = 0
LOWER_RIM = 1
LOWER_FIXED = 2


@njit(inline='always')
def _lip_step(x, y, old_x, old_y, delta_p, gap_p, contact, damping, damping_y,
              ax_scale, x_stiffness, y_stiffness, thickness, joint, rest_x, rest, cubic):
    displacement = y - rest
    force_x = ax_scale * delta_p * (joint - y) - x_stiffness * (x - rest_x)
    force_y = (ax_scale * (delta_p * x + thickness * gap_p)
               - y_stiffness * displacement * (1 + cubic * displacement**2))
    force_y += contact
    next_x = (2 * x - (1 - damping) * old_x + force_x) / (1 + damping)
    next_y = (2 * y - (1 - damping_y) * old_y + force_y) / (1 + damping_y)
    return next_x, next_y


@njit(cache=True, nogil=True, fastmath={'reassoc', 'contract'})
def coupled_cup_shift(response, impedance, duration, fs, frequency, pressure, rest, attack, boost, decay,
                      width, thickness, joint, rest_x, mass_product, quality, cup_area, gap_ratio, cubic,
                      lower_mode, rim_stiffness_ratio, rim_damping_ratio, rim_preload_m,
                      lower_frequency_ratio=1., lower_mass_ratio=1., lower_quality=0.):
    """Return the cup pressure and steady lip/contact statistics for one onset.

    Both local opening coordinates increase away from the other lip and `rest`
    is the unforced half-gap. The outer lower-lip contact is a unilateral
    spring and damper. A constant offset balances preload at zero pressure.
    Frequency and mass ratios optionally make the lower oscillator asymmetric.
    Zero lower quality uses the upper lip's open-gap quality factor.
    The last-half statistics are upper and lower opening RMS (about the
    mean), lower axial RMS, contact time fraction, and mean positive gap.
    """
    if lower_mode != LOWER_FREE and lower_mode != LOWER_RIM and lower_mode != LOWER_FIXED:
        raise ValueError('Unknown lower-lip mode.')
    if lower_mode == LOWER_RIM and (rim_stiffness_ratio < 0 or rim_damping_ratio < 0 or rim_preload_m < 0):
        raise ValueError('Rim stiffness, damping and preload must be nonnegative.')

    if (lower_frequency_ratio <= 0 or lower_mass_ratio <= 0 or lower_quality < 0
            or not np.isfinite(lower_frequency_ratio + lower_mass_ratio + lower_quality)):
        raise ValueError('Invalid lower-lip frequency ratio, mass ratio or quality.')

    count = round(duration * fs)
    trace = np.empty(count)
    taps = len(response)
    outgoing = np.zeros(2 * taps)
    cursor = taps - 1
    dt = 1 / fs
    omega = 2 * np.pi * frequency
    ax_scale = dt**2 * omega**2 / (mass_product * frequency) * 2 * width
    x_stiffness = (omega * dt)**2
    y_stiffness = x_stiffness * gap_ratio**2
    lower_omega = omega * lower_frequency_ratio
    lower_ax_scale = ax_scale / lower_mass_ratio
    lower_x_stiffness = (lower_omega * dt)**2
    lower_y_stiffness = lower_x_stiffness * gap_ratio**2
    lower_open_quality = lower_quality if lower_quality > 0 else quality
    rim_stiffness = rim_stiffness_ratio * lower_y_stiffness
    rim_damping = rim_damping_ratio * lower_omega * gap_ratio * dt
    rim_limit = rest - rim_preload_m
    preload_force = rim_stiffness * rim_preload_m
    immediate_z = impedance * (1 + response[0]) / (1 - response[0])

    ux_old = ux = lx_old = lx = rest_x
    uy_old = uy = ly_old = ly = rest
    mouthpiece_p = gap_p = jet = 0.
    total_uy = total_ly = total_lx = total_gap = 0.
    total_uy2 = total_ly2 = total_lx2 = 0.
    contacts = samples = 0

    for n in range(count):
        t = n * dt
        rise = .5 - .5 * np.cos(np.pi * t / attack) if t < attack else 1.
        if t < attack + decay:
            rise *= 1 + .5 * boost * (1 + np.cos(np.pi * max(0., t - attack) / decay))
        mouth_p = pressure * rise
        delta_p = mouth_p - mouthpiece_p
        gap = uy + ly
        damping = .5 * omega * dt / (quality if gap > 0. else .5)
        damping_y = damping * gap_ratio
        # Splitting the legacy overlap spring preserves its symmetric limit.
        collision = -3 * y_stiffness * min(0., gap)
        unx, uny = _lip_step(ux, uy, ux_old, uy_old, delta_p, gap_p, collision, damping,
                             damping_y, ax_scale, x_stiffness, y_stiffness, thickness, joint,
                             rest_x, rest, cubic)
        contact_on = lower_mode == LOWER_FIXED
        if lower_mode == LOWER_FIXED:
            lnx, lny = rest_x, rest
        else:
            rim = 0.
            if lower_mode == LOWER_RIM:
                rim = preload_force
                if ly >= rim_limit:
                    reaction = max(0., rim_stiffness * (ly - rim_limit) + rim_damping * (ly - ly_old))
                    rim -= reaction
                    contact_on = reaction > 0.
            lower_damping = .5 * lower_omega * dt / (lower_open_quality if gap > 0. else .5)
            lower_collision = collision / lower_mass_ratio
            lnx, lny = _lip_step(lx, ly, lx_old, ly_old, delta_p, gap_p,
                                 lower_collision + rim, lower_damping, lower_damping * gap_ratio,
                                 lower_ax_scale, lower_x_stiffness, lower_y_stiffness, thickness,
                                 joint, rest_x, rest, cubic)

        upper_swept = ux * (uny - uy_old) - (uy - joint) * (unx - ux_old)
        lower_swept = lx * (lny - ly_old) - (ly - joint) * (lnx - lx_old)
        swept = width * .5 * (upper_swept + lower_swept) / (2 * dt)
        ux_old, uy_old, ux, uy = ux, uy, unx, uny
        lx_old, ly_old, lx, ly = lx, ly, lnx, lny
        gap = uy + ly
        area = width * gap
        returning = 0.
        for j in range(1, min(n + 1, taps)):
            returning += response[j] * outgoing[cursor + j]
        returning /= 1 - response[0]
        if area > 1e-12:
            quadratic = RHO * (.5 / area**2 - 1 / (cup_area * area) + 1 / cup_area**2)
            inertia = RHO * thickness / (area * dt)
            linear = inertia + immediate_z
            drive = mouth_p - returning - immediate_z * swept + inertia * jet
            jet = 2 * drive / (linear + np.sqrt(linear**2 + 4 * quadratic * abs(drive)))
            mouthpiece_p = returning + immediate_z * (jet + swept)
            gap_p = mouthpiece_p - RHO * jet * abs(jet) * (1 / (cup_area * area) - 1 / cup_area**2)
        else:
            jet = 0.
            mouthpiece_p = returning + immediate_z * swept
            gap_p = mouthpiece_p
        if (not np.isfinite(mouthpiece_p) or abs(mouthpiece_p) > 3e5
                or max(abs(ux), abs(lx)) > .05 or max(abs(uy), abs(ly)) > .02):
            trace = trace[:n]
            break
        traveling = mouthpiece_p + impedance * (jet + swept)
        outgoing[cursor] = traveling
        outgoing[cursor + taps] = traveling
        cursor = taps - 1 if cursor == 0 else cursor - 1
        trace[n] = mouthpiece_p

        if n >= count // 2:
            # Subtract rest before accumulating variance to avoid cancellation.
            dyu = uy - rest
            dyl = ly - rest
            dxl = lx - rest_x
            total_uy += dyu
            total_ly += dyl
            total_lx += dxl
            total_uy2 += dyu**2
            total_ly2 += dyl**2
            total_lx2 += dxl**2
            total_gap += max(0., gap)
            contacts += int(contact_on)
            samples += 1

    if samples == 0:
        return trace, (np.nan, np.nan, np.nan, np.nan, np.nan)
    upper_rms = np.sqrt(max(0., total_uy2 / samples - (total_uy / samples)**2))
    lower_rms = np.sqrt(max(0., total_ly2 / samples - (total_ly / samples)**2))
    lower_axial_rms = np.sqrt(max(0., total_lx2 / samples - (total_lx / samples)**2))
    return trace, (upper_rms, lower_rms, lower_axial_rms, contacts / samples, total_gap / samples)
