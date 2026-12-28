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

theorem epistemic_combine_assoc (a b c : EpistemicTruth) :
    truthCombine (truthCombine a b) c = truthCombine a (truthCombine b c) := by
  cases a <;> cases b <;> cases c <;> decide

theorem epistemic_combine_idem (a : EpistemicTruth) :
    truthCombine a a = a := by
  cases a <;> decide

theorem epistemic_combine_unknown_left (a : EpistemicTruth) :
    truthCombine .unknown a = a := by
  cases a <;> decide

theorem epistemic_combine_unknown_right (a : EpistemicTruth) :
    truthCombine a .unknown = a := by
  cases a <;> decide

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
  simp only [pessimisticBound, ite_eq_right hne, Rat.div_def]
  have hmul : (passed : Rat) * (total : Rat)⁻¹ < (total : Rat) * (total : Rat)⁻¹ :=
    Rat.mul_lt_mul_of_pos_right (Rat.natCast_lt_natCast.mpr hlt) (Rat.inv_pos.mpr hp)
  simpa only [Rat.mul_inv_cancel _ (Rat.ne_of_lt hp).symm] using hmul

theorem pessimistic_bound_monotone {p₁ p₂ total : Nat} (hle : p₁ ≤ p₂) :
    pessimisticBound p₁ total ≤ pessimisticBound p₂ total := by
  by_cases h0 : total = 0
  · simp [pessimisticBound, h0]
  · simp only [pessimisticBound, ite_eq_right h0, Rat.div_def]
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
  decide (maker ≠ "") && decide (checker ≠ "") && decide (maker ≠ checker)

theorem maker_checker_disjoint (maker checker : String) :
    actorRoleValid maker checker = true ↔ maker ≠ "" ∧ checker ≠ "" ∧ maker ≠ checker := by
  simp [actorRoleValid, and_assoc]

-- Three-axis warrant algebra (Axiom A1.1 + Maker/Checker A1.4).
inductive AuthorityClass where
  | certifying
  | falsifyingOnly
  | hypothesis
  deriving DecidableEq, Repr

inductive VerificationScope where
  | exhaustive
  | partialScope
  | sampled
  deriving DecidableEq, Repr

def deriveTruth
    (raw : EpistemicTruth)
    (auth : AuthorityClass)
    (scope : VerificationScope)
    (producer verifier : String)
    (requireIndependent : Bool)
    (masked : Bool) : EpistemicTruth :=
  let authOk := decide (auth = .certifying)
  let scopeOk := decide (scope = .exhaustive)
  let indepOk := !requireIndependent ||
    (decide (producer ≠ "") && decide (verifier ≠ "") && decide (producer ≠ verifier))
  if raw = .pass && !(authOk && scopeOk && indepOk) then
    .unknown
  else
    truthMask raw masked

theorem non_certifying_never_passes
    (raw : EpistemicTruth) (scope : VerificationScope)
    (p v : String) (req masked : Bool) :
    deriveTruth raw .falsifyingOnly scope p v req masked ≠ .pass := by
  unfold deriveTruth
  cases raw <;> cases scope <;> cases req <;> cases masked <;> simp [truthMask]

theorem hypothesis_never_passes
    (raw : EpistemicTruth) (scope : VerificationScope)
    (p v : String) (req masked : Bool) :
    deriveTruth raw .hypothesis scope p v req masked ≠ .pass := by
  unfold deriveTruth
  cases raw <;> cases scope <;> cases req <;> cases masked <;> simp [truthMask]

theorem partial_no_fault_never_passes
    (auth : AuthorityClass) (p v : String) (req masked : Bool) :
    deriveTruth .pass auth .partialScope p v req masked ≠ .pass := by
  unfold deriveTruth
  cases auth <;> cases req <;> cases masked <;> simp

-- Transitive prerequisite compromise closure & retraction monotonicity.
inductive PrereqReach (edges : List (Nat × Nat)) : Nat → Nat → Prop where
  | refl (a : Nat) : PrereqReach edges a a
  | step {a b c : Nat} : (a, b) ∈ edges → PrereqReach edges b c → PrereqReach edges a c

theorem prereq_reach_trans {edges : List (Nat × Nat)} {a b c : Nat}
    (hab : PrereqReach edges a b) (hbc : PrereqReach edges b c) :
    PrereqReach edges a c := by
  induction hab with
  | refl _ => exact hbc
  | step hedge _ ih => exact PrereqReach.step hedge (ih hbc)

theorem retraction_propagates_trans (edges : List (Nat × Nat))
    (retracted : Nat → Prop)
    (hclosed : ∀ {a b}, (a, b) ∈ edges → retracted a → retracted b)
    {x y : Nat} (hreach : PrereqReach edges x y) (hx : retracted x) :
    retracted y := by
  induction hreach with
  | refl _ => exact hx
  | step hedge _ ih => exact ih (hclosed hedge hx)

-- Kraft-valid prefix-free binary code bound.
theorem kraft_two_part_monotone {k1 k2 extraBits : Nat} (hle : k1 ≤ k2) :
    k1 + extraBits ≤ k2 + extraBits :=
  Nat.add_le_add_right hle extraBits

inductive PrefixTree where
  | leaf
  | branch (l r : PrefixTree)
  deriving DecidableEq, Repr

def treeDepth : PrefixTree → Nat
  | .leaf => 0
  | .branch l r => 1 + max (treeDepth l) (treeDepth r)

def kraftWeight (d : Nat) : PrefixTree → Nat
  | .leaf => 2 ^ d
  | .branch l r =>
    match d with
    | 0 => 2
    | d' + 1 => kraftWeight d' l + kraftWeight d' r

theorem kraft_prefix_code_bound : ∀ (t : PrefixTree) (d : Nat),
    treeDepth t ≤ d → kraftWeight d t ≤ 2 ^ d
  | .leaf, d, _ => by
    simp [kraftWeight]
  | .branch l r, d, h => by
    cases d with
    | zero =>
      simp [treeDepth] at h
    | succ d' =>
      have hl : treeDepth l ≤ d' := by
        simp [treeDepth] at h
        omega
      have hr : treeDepth r ≤ d' := by
        simp [treeDepth] at h
        omega
      have ihl := kraft_prefix_code_bound l d' hl
      have ihr := kraft_prefix_code_bound r d' hr
      have hpow : 2 ^ (d' + 1) = 2 ^ d' + 2 ^ d' := by
        rw [Nat.pow_succ]
        omega
      simp only [kraftWeight]
      omega

def auditDowngradeCompromised (t : EpistemicTruth) (compromised : Bool) : EpistemicTruth :=
  if compromised && decide (t = .pass) then .unknown else t

theorem compromised_rule_excluded_from_clean (t : EpistemicTruth) :
    auditDowngradeCompromised t true ≠ .pass := by
  cases t <;> decide

-- Proof ceilings, verification calculi, and warrant minting context.
inductive ProofCeiling where
  | A | B | C | D
  deriving DecidableEq, Repr

inductive VerificationCalculus where
  | deductiveExhaustive
  | deductiveFalsifiable
  | inductiveEmpirical
  deriving DecidableEq, Repr

def capByProofCeiling
    (t : EpistemicTruth) (ceiling : ProofCeiling) (calcKind : VerificationCalculus) :
    EpistemicTruth :=
  if decide (t = .pass) &&
      (decide (calcKind = .inductiveEmpirical) ||
       decide (ceiling = .C) || decide (ceiling = .D)) then
    .unknown
  else
    t

theorem proof_ceiling_empirical_never_passes (t : EpistemicTruth) (c : ProofCeiling) :
    capByProofCeiling t c .inductiveEmpirical ≠ .pass := by
  cases t <;> cases c <;> decide

theorem proof_ceiling_cd_never_passes
    (t : EpistemicTruth) (calcKind : VerificationCalculus) :
    capByProofCeiling t .C calcKind ≠ .pass ∧ capByProofCeiling t .D calcKind ≠ .pass := by
  cases t <;> cases calcKind <;> decide

structure WarrantContext where
  authority : AuthorityClass
  scope : VerificationScope
  proofCeiling : ProofCeiling
  calculus : VerificationCalculus
  independentOk : Bool
  masked : Bool
  compromised : Bool
  truncated : Bool
  hasActiveCaveats : Bool
  deriving DecidableEq, Repr

def warrantEvaluate (raw : EpistemicTruth) (ctx : WarrantContext) : EpistemicTruth :=
  if raw ≠ .pass then
    raw
  else
    let authOk := decide (ctx.authority = .certifying)
    let scopeOk := decide (ctx.scope = .exhaustive)
    let ceilOk := decide (ctx.proofCeiling = .A) || decide (ctx.proofCeiling = .B)
    let calcOk := decide (ctx.calculus ≠ .inductiveEmpirical)
    let completeOk := !ctx.masked && !ctx.compromised && !ctx.truncated && !ctx.hasActiveCaveats
    if authOk && scopeOk && ctx.independentOk && ceilOk && calcOk && completeOk then
      .pass
    else
      .unknown

theorem warrant_truncated_never_passes (raw : EpistemicTruth) (ctx : WarrantContext)
    (ht : ctx.truncated = true) :
    warrantEvaluate raw ctx ≠ .pass := by
  unfold warrantEvaluate
  cases raw <;> simp [ht]

theorem warrant_caveat_never_passes (raw : EpistemicTruth) (ctx : WarrantContext)
    (hc : ctx.hasActiveCaveats = true) :
    warrantEvaluate raw ctx ≠ .pass := by
  unfold warrantEvaluate
  cases raw <;> simp [hc]

theorem warrant_compromised_never_passes (raw : EpistemicTruth) (ctx : WarrantContext)
    (hc : ctx.compromised = true) :
    warrantEvaluate raw ctx ≠ .pass := by
  unfold warrantEvaluate
  cases raw <;> simp [hc]

theorem warrant_empirical_never_passes (raw : EpistemicTruth) (ctx : WarrantContext)
    (he : ctx.calculus = .inductiveEmpirical) :
    warrantEvaluate raw ctx ≠ .pass := by
  unfold warrantEvaluate
  cases raw <;> simp [he]

theorem warrant_non_certifying_never_passes (raw : EpistemicTruth) (ctx : WarrantContext)
    (ha : ctx.authority ≠ .certifying) :
    warrantEvaluate raw ctx ≠ .pass := by
  unfold warrantEvaluate
  cases raw <;> simp [ha]

theorem warrant_fail_preserved (raw : EpistemicTruth) (ctx : WarrantContext)
    (hf : raw = .fail ∨ raw = .conflict) :
    warrantEvaluate raw ctx = raw := by
  rcases hf with rfl | rfl <;> simp [warrantEvaluate]

-- Datalog Hypothesis Firewall: authority meet semilattice.
def authorityRank : AuthorityClass → Nat
  | .hypothesis => 0
  | .falsifyingOnly => 1
  | .certifying => 2

def meetAuthority (a b : AuthorityClass) : AuthorityClass :=
  if authorityRank a ≤ authorityRank b then a else b

theorem datalog_authority_meet_comm (a b : AuthorityClass) :
    meetAuthority a b = meetAuthority b a := by
  cases a <;> cases b <;> decide

theorem datalog_authority_meet_assoc (a b c : AuthorityClass) :
    meetAuthority (meetAuthority a b) c = meetAuthority a (meetAuthority b c) := by
  cases a <;> cases b <;> cases c <;> decide

theorem datalog_hypothesis_firewall_left (a : AuthorityClass) :
    meetAuthority .hypothesis a = .hypothesis := by
  cases a <;> decide

theorem datalog_hypothesis_firewall_right (a : AuthorityClass) :
    meetAuthority a .hypothesis = .hypothesis := by
  cases a <;> decide

-- Origin precedence & default epistemic authority.
inductive OriginKind where
  | proved
  | measured
  | observed
  | tested
  | static
  | derived
  | fitted
  | literaturePrior
  | simulated
  | proceduralMicro
  | declared
  | inferred
  deriving DecidableEq, Repr

def defaultAuthority : OriginKind → AuthorityClass
  | .proved | .measured | .observed | .tested => .certifying
  | .static | .derived => .falsifyingOnly
  | .fitted | .literaturePrior | .simulated | .proceduralMicro | .declared | .inferred =>
      .hypothesis

def originPrecedence : OriginKind → Nat
  | .proved => 4
  | .measured | .observed => 3
  | .tested | .static => 2
  | .derived => 1
  | .fitted | .literaturePrior | .simulated | .proceduralMicro | .declared | .inferred => 0

theorem origin_proved_strictly_highest (o : OriginKind) (hne : o ≠ .proved) :
    originPrecedence o < originPrecedence .proved := by
  cases o <;> simp [originPrecedence] at hne ⊢

theorem origin_zero_precedence_is_hypothesis (o : OriginKind) (h : originPrecedence o = 0) :
    defaultAuthority o = .hypothesis := by
  cases o <;> simp [originPrecedence, defaultAuthority] at h ⊢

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

-- Target-UI provenance, state reachability, safety, injectivity, and focus-trap laws.
inductive UIProvenance where
  | observed | inferred | declared
  deriving DecidableEq

def provenanceCeiling (p : UIProvenance) (t : EpistemicTruth) : EpistemicTruth :=
  match p, t with
  | .inferred, .pass => .unknown
  | _, other => other

theorem inferred_snapshot_never_verifies (t : EpistemicTruth) :
    provenanceCeiling .inferred t ≠ .pass := by
  cases t <;> decide

def stepReach (edges : List (Nat × Nat)) (visited : List Nat) : List Nat :=
  visited ++ (edges.filter (fun e => visited.contains e.1)).map Prod.snd

def reachIter (edges : List (Nat × Nat)) : Nat → List Nat → List Nat
  | 0, visited => visited
  | k + 1, visited => reachIter edges k (stepReach edges visited)

private theorem step_reach_closed {edges : List (Nat × Nat)} {visited : List Nat}
    (hclosed : ∀ e ∈ edges, e.1 ∈ visited → e.2 ∈ visited) :
    ∀ x ∈ stepReach edges visited, x ∈ visited := by
  intro x hx
  rw [stepReach, List.mem_append] at hx
  rcases hx with hv | hm
  · exact hv
  · obtain ⟨e, hf, rfl⟩ := List.mem_map.mp hm
    obtain ⟨he, hsrc⟩ := List.mem_filter.mp hf
    exact hclosed e he (List.contains_iff_mem.mp hsrc)

theorem intent_unreachable_sound {edges : List (Nat × Nat)} {visited : List Nat} {target : Nat}
    (hclosed : ∀ e ∈ edges, e.1 ∈ visited → e.2 ∈ visited) (hnot : target ∉ visited) (k : Nat) :
    target ∉ reachIter edges k visited := by
  induction k generalizing visited with
  | zero => exact hnot
  | succ n ih =>
    have hsub : ∀ x ∈ stepReach edges visited, x ∈ visited := step_reach_closed hclosed
    have hclosed' : ∀ e ∈ edges, e.1 ∈ stepReach edges visited → e.2 ∈ stepReach edges visited := by
      intro e he hsrc
      rw [stepReach, List.mem_append]
      exact Or.inl (hclosed e he (hsub e.1 hsrc))
    have hnot' : target ∉ stepReach edges visited := fun hm => hnot (hsub target hm)
    exact ih hclosed' hnot'

def hasOutgoing (edges : List (Nat × Nat)) (s : Nat) : Bool :=
  edges.any (fun e => decide (e.1 = s))

theorem dead_end_blocks_completion {edges : List (Nat × Nat)} {s t : Nat}
    (hdead : hasOutgoing edges s = false) (hne : t ≠ s) (k : Nat) :
    t ∉ reachIter edges k [s] := by
  have hclosed : ∀ e ∈ edges, e.1 ∈ [s] → e.2 ∈ [s] := by
    intro e he hsrc
    have heq : e.1 = s := by simpa using hsrc
    have htrue : hasOutgoing edges s = true :=
      List.any_eq_true.mpr ⟨e, he, by simp [heq]⟩
    simp [hdead] at htrue
  have hnot : t ∉ [s] := by simpa using hne
  exact intent_unreachable_sound hclosed hnot k

def destructiveSafe (destructive reversible confirmed : Bool) : Bool :=
  !destructive || reversible || confirmed

theorem destructive_guard_required (reversible confirmed : Bool) :
    destructiveSafe true reversible confirmed = true ↔ reversible = true ∨ confirmed = true := by
  cases reversible <;> cases confirmed <;> decide

theorem ambiguous_control_not_injective {α β γ : Type}
    (label : α → β) (target : α → γ) {x y : α}
    (hlabel : label x = label y) (htarget : target x ≠ target y) (decode : β → γ) :
    ¬ (decode (label x) = target x ∧ decode (label y) = target y) := by
  intro ⟨hx, hy⟩
  apply htarget
  rw [← hx, hlabel, hy]

def modalFocusContained (inModal : Nat → Bool) (edges : List (Nat × Nat)) : Bool :=
  edges.all (fun (u, v) => !inModal u || inModal v)

theorem modal_focus_escape {inModal : Nat → Bool} {edges : List (Nat × Nat)} {u v : Nat}
    (hedge : (u, v) ∈ edges) (hu : inModal u = true) (hv : inModal v = false) :
    modalFocusContained inModal edges = false := by
  unfold modalFocusContained
  cases hall : edges.all (fun (a, b) => !inModal a || inModal b) with
  | false => rfl
  | true =>
    have hpair := List.all_eq_true.mp hall (u, v) hedge
    simp [hu, hv] at hpair

end EpistemicKernel
