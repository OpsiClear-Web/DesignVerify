import Std

/-!
Domain-agnostic Deduction–Reduction–Induction (D–R–I) epistemic kernel.

Proves the universal 4-valued truth lattice (PASS / UNKNOWN / FAIL / CONFLICT),
Axiom A1.1 (REVIEW / NO_FAULT_OBSERVED / masked / analogical probes never verify PASS),
pessimistic semimeasure coverage bounds, abductive minimal hitting sets & refutation,
Maker/Checker separation (A1.4), and prerequisite compromise propagation.

Depends only on Lean's `Std` so downstream repositories can import it directly.
-/

namespace EpistemicKernel

-- Deductive 4-valued epistemic truth lattice.
inductive EpistemicTruth where
  | pass | unknown | fail | conflict
  deriving DecidableEq

def truthRank : EpistemicTruth → Nat
  | .pass => 0
  | .unknown => 1
  | .fail => 2
  | .conflict => 3

def truthAnd (a b : EpistemicTruth) : EpistemicTruth :=
  if truthRank a ≥ truthRank b then a else b

def aggregateTruth : List EpistemicTruth → EpistemicTruth
  | [] => .unknown
  | x :: xs => xs.foldl truthAnd x

def truthCombine (a b : EpistemicTruth) : EpistemicTruth :=
  match a, b with
  | .conflict, _ | _, .conflict => .conflict
  | .fail, .pass | .pass, .fail => .conflict
  | .fail, _ | _, .fail => .fail
  | .pass, _ | _, .pass => .pass
  | .unknown, .unknown => .unknown

def truthMask (t : EpistemicTruth) (masked : Bool) : EpistemicTruth :=
  if masked && decide (t = .pass) then .unknown else t

theorem epistemic_and_comm (a b : EpistemicTruth) :
    truthAnd a b = truthAnd b a := by
  cases a <;> cases b <;> decide

theorem epistemic_and_assoc (a b c : EpistemicTruth) :
    truthAnd (truthAnd a b) c = truthAnd a (truthAnd b c) := by
  cases a <;> cases b <;> cases c <;> decide

theorem epistemic_and_fail_absorbs (t : EpistemicTruth) :
    truthAnd t .fail = .fail ∨ truthAnd t .fail = .conflict := by
  cases t <;> decide

theorem epistemic_and_unknown_never_passes (t : EpistemicTruth) :
    truthAnd t .unknown ≠ .pass := by
  cases t <;> decide

theorem epistemic_combine_comm (a b : EpistemicTruth) :
    truthCombine a b = truthCombine b a := by
  cases a <;> cases b <;> decide

theorem epistemic_combine_conflict :
    truthCombine .fail .pass = .conflict ∧ truthCombine .pass .fail = .conflict := by
  decide

theorem epistemic_mask_never_passes (t : EpistemicTruth) :
    truthMask t true ≠ .pass := by
  cases t <;> decide

theorem epistemic_empty_never_passes :
    aggregateTruth [] = .unknown := rfl

-- Inductive calculus: pessimistic semimeasure closure and exact discrete bounds.
def pessimisticBound (passed total : Nat) : Rat :=
  if total = 0 then 0 else (passed : Rat) / (total : Rat)

theorem pessimistic_bound_strictly_below_one {passed observed total : Nat}
    (hpo : passed ≤ observed) (hob : observed < total) :
    pessimisticBound passed total < 1 := by
  have hlt : passed < total := Nat.lt_of_le_of_lt hpo hob
  have hpos : 0 < total := Nat.lt_of_le_of_lt (Nat.zero_le _) hlt
  have hne : total ≠ 0 := Nat.ne_of_gt hpos
  have hp : 0 < (total : Rat) := Rat.natCast_pos.mpr hpos
  simp only [pessimisticBound, if_neg hne, Rat.div_def]
  have hmul : (passed : Rat) * (total : Rat)⁻¹ < (total : Rat) * (total : Rat)⁻¹ :=
    Rat.mul_lt_mul_of_pos_right (Rat.natCast_lt_natCast.mpr hlt) (Rat.inv_pos.mpr hp)
  simpa only [Rat.mul_inv_cancel _ (Rat.ne_of_lt hp).symm] using hmul

theorem pessimistic_bound_monotone {p₁ p₂ total : Nat} (hle : p₁ ≤ p₂) :
    pessimisticBound p₁ total ≤ pessimisticBound p₂ total := by
  by_cases h0 : total = 0
  · simp [pessimisticBound, h0]
  · simp only [pessimisticBound, if_neg h0, Rat.div_def]
    have hp : 0 < (total : Rat) := Rat.natCast_pos.mpr (Nat.pos_of_ne_zero h0)
    exact Rat.mul_le_mul_of_nonneg_right (Rat.natCast_le_natCast.mpr hle) (Rat.le_of_lt (Rat.inv_pos.mpr hp))

theorem beta_update_additive (a₀ b₀ k₁ k₂ n₁ n₂ : Nat) :
    (a₀ + k₁) + k₂ = a₀ + (k₁ + k₂) ∧ (b₀ + n₁) + n₂ = b₀ + (n₁ + n₂) := by
  omega

def zeroDefectTail (q : Rat) (n : Nat) : Rat :=
  q ^ n

theorem zero_defect_tail_pos {q : Rat} (hq : 0 < q) (n : Nat) :
    0 < zeroDefectTail q n := by
  induction n with
  | zero => simp [zeroDefectTail]; decide
  | succ k ih =>
    simp only [zeroDefectTail, Rat.pow_succ] at ih ⊢
    exact Rat.mul_pos ih hq

theorem zero_defect_more_samples_tighter {q : Rat} (hq0 : 0 < q) (hq1 : q < 1) (n : Nat) :
    zeroDefectTail q (n + 1) < zeroDefectTail q n := by
  have hpos : 0 < zeroDefectTail q n := zero_defect_tail_pos hq0 n
  simp only [zeroDefectTail, Rat.pow_succ] at hpos ⊢
  simpa only [Rat.mul_one] using Rat.mul_lt_mul_of_pos_left hq1 hpos

-- Abductive calculus: minimal hitting sets and necessary-prediction refutation.
def hitsSet (cover : List Nat) (faults : List Nat) : Bool :=
  faults.all (fun f => cover.contains f)

def isHittingSet (mechanisms : List (List Nat)) (chosen : List Nat) (faults : List Nat) : Bool :=
  faults.all (fun f => chosen.any (fun m => (mechanisms.getD m []).contains f))

def isMinimalHittingSet (mechanisms : List (List Nat)) (chosen : List Nat) (faults : List Nat) : Bool :=
  isHittingSet mechanisms chosen faults &&
    (List.range chosen.length).all (fun idx =>
      !isHittingSet mechanisms (chosen.eraseIdx idx) faults)

def mechanismConsistent (necessary cleanUnmasked : List Nat) : Bool :=
  necessary.all (fun r => !cleanUnmasked.contains r)

theorem hitting_set_covers_all {mechanisms : List (List Nat)} {chosen faults : List Nat}
    (h : isHittingSet mechanisms chosen faults = true) {f : Nat} (hf : f ∈ faults) :
    ∃ m ∈ chosen, f ∈ mechanisms.getD m [] := by
  have hf' := List.all_eq_true.mp h f hf
  obtain ⟨m, hm, hc⟩ := List.any_eq_true.mp hf'
  exact ⟨m, hm, List.contains_iff_mem.mp hc⟩

theorem minimal_hitting_set_irredundant {mechanisms : List (List Nat)} {chosen faults : List Nat}
    (h : isMinimalHittingSet mechanisms chosen faults = true) {idx : Nat} (hidx : idx < chosen.length) :
    isHittingSet mechanisms (chosen.eraseIdx idx) faults = false := by
  have hpair := Bool.and_eq_true_iff.mp h
  have hdrop := List.all_eq_true.mp hpair.2 idx (List.mem_range.mpr hidx)
  cases hx : isHittingSet mechanisms (chosen.eraseIdx idx) faults with
  | false => rfl
  | true => simp [hx] at hdrop

def coverPriorCost (chosen : List Nat) (unitPrior : Rat) : Rat :=
  (chosen.length : Rat) * unitPrior

theorem single_cause_beats_split {m m₁ m₂ : Nat} {unitPrior : Rat} (hpos : 0 < unitPrior) :
    coverPriorCost [m] unitPrior < coverPriorCost [m₁, m₂] unitPrior := by
  simp only [coverPriorCost, List.length_cons, List.length_nil]
  grind

theorem unmasked_clean_refutes_necessary {necessary cleanUnmasked : List Nat} {r : Nat}
    (hnec : r ∈ necessary) (hclean : r ∈ cleanUnmasked) :
    mechanismConsistent necessary cleanUnmasked = false := by
  unfold mechanismConsistent
  cases hc : necessary.all (fun x => !cleanUnmasked.contains x) with
  | false => rfl
  | true =>
    have hr := List.all_eq_true.mp hc r hnec
    have hnot : r ∉ cleanUnmasked := by simpa using hr
    exact absurd hclean hnot

-- Ontological prerequisite propagation.
def compromisedDownstream (edges : List (Nat × Nat)) (failed : List Nat) (target : Nat) : Bool :=
  edges.any (fun (src, tgt) => failed.contains src && decide (tgt = target))

theorem prerequisite_fail_propagates {edges : List (Nat × Nat)} {failed : List Nat} {src tgt : Nat}
    (hedge : (src, tgt) ∈ edges) (hfail : src ∈ failed) :
    compromisedDownstream edges failed tgt = true := by
  refine List.any_eq_true.mpr ⟨(src, tgt), hedge, ?_⟩
  simp [hfail]

-- Hardened epistemic soundness, disjunctive refutation, Maker/Checker
-- separation (A1.4), MDL specificity, and analogical transfer laws.
def reviewStatus : EpistemicTruth := .unknown
def autoNoFault : EpistemicTruth := .unknown
def analogicalProbe : EpistemicTruth := .unknown

theorem epistemic_review_never_passes (t : EpistemicTruth) :
    truthAnd t reviewStatus ≠ .pass := by
  cases t <;> decide

theorem auto_clean_never_verifies (doc : EpistemicTruth) (hdoc : doc ≠ .pass) :
    truthCombine autoNoFault doc ≠ .pass := by
  cases doc <;> simp_all [autoNoFault, truthCombine]

def mechanismDisjunctConsistent (primary cleanUnmasked : List Nat) : Bool :=
  primary.isEmpty || primary.any (fun r => !cleanUnmasked.contains r)

theorem all_primary_clean_refutes {primary cleanUnmasked : List Nat}
    (hne : primary ≠ []) (hall : ∀ r ∈ primary, r ∈ cleanUnmasked) :
    mechanismDisjunctConsistent primary cleanUnmasked = false := by
  cases primary with
  | nil => contradiction
  | cons head tail =>
    unfold mechanismDisjunctConsistent
    simp only [List.isEmpty_cons, Bool.false_or]
    cases ha : (head :: tail).any (fun r => !cleanUnmasked.contains r) with
    | false => rfl
    | true =>
      obtain ⟨r, hr, hnot⟩ := List.any_eq_true.mp ha
      have hmem : r ∈ cleanUnmasked := hall r hr
      have hfalse : ¬ r ∈ cleanUnmasked := by simpa using hnot
      exact absurd hmem hfalse

def actorRoleValid (maker checker : String) : Bool :=
  decide (maker ≠ checker)

theorem maker_checker_disjoint (maker checker : String) :
    actorRoleValid maker checker = true ↔ maker ≠ checker := by
  simp [actorRoleValid]

theorem specific_mechanism_beats_broad {p₁ p₂ : Rat} (h1 : 0 < p₁) (hlt : p₁ < p₂) :
    (1 : Rat) / p₂ < (1 : Rat) / p₁ := by
  have h2 : 0 < p₂ := by grind
  rw [Rat.div_def, Rat.div_def, Rat.one_mul, Rat.one_mul]
  have hinv1 : 0 < p₁⁻¹ := Rat.inv_pos.mpr h1
  have hinv2 : 0 < p₂⁻¹ := Rat.inv_pos.mpr h2
  have hstep := Rat.mul_lt_mul_of_pos_right hlt (Rat.mul_pos hinv1 hinv2)
  have hl : p₁ * (p₁⁻¹ * p₂⁻¹) = p₂⁻¹ := by
    rw [← Rat.mul_assoc, Rat.mul_inv_cancel _ (Rat.ne_of_lt h1).symm, Rat.one_mul]
  have hr : p₂ * (p₁⁻¹ * p₂⁻¹) = p₁⁻¹ := by
    rw [Rat.mul_comm p₁⁻¹ p₂⁻¹, ← Rat.mul_assoc, Rat.mul_inv_cancel _ (Rat.ne_of_lt h2).symm, Rat.one_mul]
  simpa only [hl, hr] using hstep

theorem analogy_preserves_counterexample {α β : Type} (φ : α → β)
    (Ps : α → Prop) (Pt : β → Prop)
    (hiso : ∀ x, Pt (φ x) ↔ Ps x) {x : α} (hfail : ¬ Ps x) :
    ¬ Pt (φ x) := fun hpt => hfail ((hiso x).mp hpt)

theorem analogy_alone_never_verifies :
    analogicalProbe ≠ .pass := by
  decide

end EpistemicKernel
