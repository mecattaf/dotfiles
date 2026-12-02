
#[cfg(test)]
mod performance_review_regressions {
    use super::*;

    #[test]
    fn starting_a_cast_in_the_dark_releases_its_pending_callbacks() {
        let mut held = HeldFrames::new();
        held.set_dark(true);
        assert!(held.pass("term", vec![1u32]).is_empty());
        let recast = held.cast(HashSet::from(["term".to_string()]));
        assert_eq!(recast.drawn, vec![1]);
        assert!(recast.released.is_empty());
        assert!(held.trickle().unwrap().is_empty(), "released once");
    }

    #[test]
    fn a_window_hidden_during_dark_stays_held_on_wake() {
        let mut held = HeldFrames::new();
        held.set_dark(true);
        assert!(held.pass("term", vec![1u32]).is_empty());
        held.hide("term");
        assert!(held.pass("term", vec![2]).is_empty());
        assert!(held.set_dark(false).is_empty(), "window is still hidden");
        assert_eq!(held.show("term"), Some(vec![1, 2]));
    }
}

#[cfg(test)]
mod visibility_in_the_dark_regressions {
    use super::*;

    #[test]
    fn showing_a_hidden_window_in_the_dark_keeps_its_callbacks_held() {
        let mut held = HeldFrames::new();
        held.hide("term");
        held.pass("term", vec![1u32]);
        held.set_dark(true);
        assert_eq!(held.show("term"), Some(vec![]), "shown, but still dark");
        assert!(!held.is_hidden("term"));
        assert_eq!(held.set_dark(false), vec![1]);
    }

    #[test]
    fn showing_all_windows_in_the_dark_keeps_their_callbacks_held() {
        let mut held = HeldFrames::new();
        held.hide("term");
        held.pass("term", vec![1u32]);
        held.set_dark(true);
        assert_eq!(held.show_all(), vec![("term".to_string(), vec![])]);
        assert!(!held.is_hidden("term"));
        assert_eq!(held.set_dark(false), vec![1]);
    }

    #[test]
    fn a_cast_started_after_a_window_hides_in_the_dark_drains_both_commits() {
        let mut held = HeldFrames::new();
        held.set_dark(true);
        held.pass("term", vec![1u32]);
        held.hide("term");
        held.pass("term", vec![2]);
        let recast = held.cast(HashSet::from(["term".to_string()]));
        assert_eq!(recast.released, vec![("term".to_string(), vec![1, 2])]);
        assert!(held.trickle().unwrap().is_empty());
        assert!(held.set_dark(false).is_empty());
    }
}

#[cfg(test)]
mod transition_model_review {
    use super::*;

    fn same(mut actual: Vec<u32>, mut expected: Vec<u32>, step: usize) {
        actual.sort_unstable();
        expected.sort_unstable();
        assert_eq!(actual, expected, "transition {step}");
    }

    #[test]
    fn callbacks_follow_visibility_darkness_and_casts_across_transitions() {
        let mut held = HeldFrames::new();
        let mut hidden: HashSet<String> = HashSet::new();
        let mut casts: HashSet<String> = HashSet::new();
        let mut dark = false;
        let mut pending: HashMap<String, Vec<u32>> = HashMap::new();
        let mut seed = 0x15617839u64;
        let mut id = 0u32;
        for step in 0..20000 {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            let window = format!("term-{}", (seed >> 33) % 3);
            match (seed >> 32) % 9 {
                0 => {
                    id += 1;
                    let expected = if (hidden.contains(&window) || dark)
                        && !casts.contains(&window)
                    {
                        let waiting = pending.entry(window.clone()).or_default();
                        waiting.push(id);
                        let over = waiting.len().saturating_sub(HELD_AT_MOST);
                        waiting.drain(..over).collect()
                    } else {
                        vec![id]
                    };
                    same(held.pass(&window, vec![id]), expected, step);
                }
                1 => {
                    let changed = hidden.insert(window.clone()) && !casts.contains(&window);
                    assert_eq!(held.hide(&window), changed, "hide {step}");
                }
                2 => {
                    let expected = if hidden.remove(&window) && !casts.contains(&window) {
                        Some(if dark { vec![] } else {
                            pending.remove(&window).unwrap_or_default()
                        })
                    } else { None };
                    let actual = held.show(&window);
                    assert_eq!(actual.is_some(), expected.is_some(), "show {step}");
                    same(actual.unwrap_or_default(), expected.unwrap_or_default(), step);
                }
                3 => {
                    dark = !dark;
                    let ready: Vec<_> = pending.keys()
                        .filter(|window| !dark && (!hidden.contains(*window) || casts.contains(*window)))
                        .cloned().collect();
                    let expected = ready.iter().flat_map(|window| pending.remove(window).unwrap()).collect();
                    same(held.set_dark(dark), expected, step);
                }
                4 => {
                    let selected: HashSet<_> = (0..3)
                        .filter(|n| seed & (1 << n) != 0)
                        .map(|n| format!("term-{n}")).collect();
                    let expected: Vec<_> = selected.difference(&casts)
                        .flat_map(|window| pending.remove(window).unwrap_or_default()).collect();
                    let mut expected_suspended: Vec<_> = casts.difference(&selected)
                        .filter(|window| hidden.contains(*window)).cloned().collect();
                    let recast = held.cast(selected.clone());
                    same(recast.released.into_iter().flat_map(|(_, callbacks)| callbacks).chain(recast.drawn).collect(), expected, step);
                    let mut actual_suspended = recast.held;
                    actual_suspended.sort(); expected_suspended.sort();
                    assert_eq!(actual_suspended, expected_suspended, "cast {step}");
                    casts = selected;
                }
                5 => {
                    let expected: Vec<_> = hidden.iter()
                        .flat_map(|window| if dark { vec![] } else {
                            pending.remove(window).unwrap_or_default()
                        }).collect();
                    same(held.show_all().into_iter().flat_map(|(_, callbacks)| callbacks).collect(), expected, step);
                    hidden.clear();
                }
                6 => {
                    let expected: Vec<_> = pending.drain().flat_map(|(_, callbacks)| callbacks).collect();
                    let actual = held.trickle();
                    assert_eq!(actual.is_some(), dark || !hidden.is_empty(), "trickle {step}");
                    same(actual.unwrap_or_default(), expected, step);
                }
                7 => {
                    same(held.take(&window), pending.remove(&window).unwrap_or_default(), step);
                }
                8 => {
                    hidden.remove(&window);
                    pending.remove(&window);
                    held.forget(&window);
                }
                _ => unreachable!(),
            }
        }
        same(held.trickle().unwrap_or_default(), pending.into_values().flatten().collect(), 20000);
    }
}
