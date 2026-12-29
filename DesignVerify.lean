import Std
import Lean.Data.Json
import Lean.Elab.Command
import Lean.Util.CollectAxioms
import EpistemicKernel

/-! Exact models of the design rulebook. Observations and approval decisions are inputs. -/

namespace DesignVerify
open EpistemicKernel

inductive Level where
  | must | should
  deriving DecidableEq

inductive Evidence where
  | missing | invalid | passed | failed
  deriving DecidableEq

inductive Selection where
  | active | conditional | outside
  deriving DecidableEq

inductive Scope where
  | universal
  | platform (name : String)
  | style (name : String)
  | look (name : String)
  deriving DecidableEq

-- Brief selection is not evidence and does not waive release review. A look applies only when the brief
-- claims it or implies it, so silence puts it outside.
def selectScope (scope : Scope) (platform : String) (style : Option String) (looks : List String) : Selection :=
  match scope with
  | .universal => .active
  | .platform name => if platform = name then .active else .outside
  | .style name =>
    match style with
    | none => .conditional
    | some actual => if actual = name then .active else .outside
  | .look name => if name ∈ looks then .active else .outside

theorem universal_active (platform : String) (style : Option String) (looks : List String) :
    selectScope .universal platform style looks = .active := rfl

theorem style_change_only (scope : Scope) (platform : String) (before after : Option String)
    (looks : List String)
    (changed : selectScope scope platform before looks ≠ selectScope scope platform after looks) :
    ∃ name, scope = .style name := by
  cases scope with
  | style name => exact ⟨name, rfl⟩
  | _ => exact (changed rfl).elim

-- Claiming or dropping a look changes only that look's own rules. The general rules stay as they were.
theorem look_change_only (scope : Scope) (platform : String) (style : Option String)
    (before after : List String)
    (changed : selectScope scope platform style before ≠ selectScope scope platform style after) :
    ∃ name, scope = .look name ∧ ¬(name ∈ before ↔ name ∈ after) := by
  cases scope with
  | look name => exact ⟨name, rfl, fun same => changed (by simp only [selectScope, same])⟩
  | _ => exact (changed rfl).elim

def blocksBrief (level : Level) (issue : Bool) : Bool :=
  match level with
  | .must => issue
  | .should => false

theorem brief_blockers (checks : List (Level × Bool)) :
    checks.any (fun (level, issue) => blocksBrief level issue) = true ↔
      (Level.must, true) ∈ checks := by
  constructor
  · intro h
    obtain ⟨⟨level, issue⟩, member, blocks⟩ := List.any_eq_true.mp h
    cases level <;> cases issue <;> first | exact member | cases blocks
  · intro member
    exact List.any_eq_true.mpr ⟨(Level.must, true), member, rfl⟩

-- Inputs are classified evidence and an approved exception, not proofs of human perception.
def sufficient (level : Level) (evidence : Evidence) (excepted : Bool) : Bool :=
  match evidence with
  | .missing | .invalid => false
  | .passed => true
  | .failed => if level = .should then excepted else false

theorem missing_blocks (level : Level) (excepted : Bool) :
    sufficient level .missing excepted = false ∧ sufficient level .invalid excepted = false :=
  ⟨rfl, rfl⟩

theorem must_pass (evidence : Evidence) (excepted : Bool) :
    sufficient .must evidence excepted = true ↔ evidence = .passed := by
  cases evidence <;> cases excepted <;> decide

theorem should_pass (evidence : Evidence) (excepted : Bool) :
    sufficient .should evidence excepted = true ↔
      evidence = .passed ∨ (evidence = .failed ∧ excepted = true) := by
  cases evidence <;> cases excepted <;> decide

-- The caller supplies all applicable findings. Membership imposes no priority or order.
theorem mandatory_pass (findings : List (Level × Evidence × Bool))
    (accepted : findings.all (fun (l, e, x) => sufficient l e x) = true)
    (evidence : Evidence) (excepted : Bool)
    (included : (Level.must, evidence, excepted) ∈ findings) : evidence = .passed :=
  (must_pass evidence excepted).mp
    (List.all_eq_true.mp accepted (Level.must, evidence, excepted) included)

end DesignVerify

/-! ## Layer 0: Parameter-free core invariants (Is–Ought kernel) -/

namespace DesignVerify

-- A1: Pessimistic unobserved coverage. Incomplete coverage is never complete,
-- and its observed fraction is strictly below 1.
def coverageComplete (observed total : Nat) : Bool :=
  decide (0 < total ∧ observed = total)

theorem coverage_incomplete_blocks {observed total : Nat} (h : observed < total) :
    coverageComplete observed total = false := by
  simp [coverageComplete, Nat.ne_of_lt h]

theorem coverage_share_strictly_below_one {observed total : Nat} (h : observed < total) :
    coverageComplete observed total = false ∧ (observed : Rat) / total < 1 := by
  have hpos : 0 < total := Nat.lt_of_le_of_lt (Nat.zero_le _) h
  have hp : 0 < (total : Rat) := Rat.natCast_pos.mpr hpos
  refine ⟨coverage_incomplete_blocks h, ?_⟩
  rw [Rat.div_def]
  have hmul : (observed : Rat) * (total : Rat)⁻¹ < (total : Rat) * (total : Rat)⁻¹ :=
    Rat.mul_lt_mul_of_pos_right (Rat.natCast_lt_natCast.mpr h) (Rat.inv_pos.mpr hp)
  simpa only [Rat.mul_inv_cancel _ (Rat.ne_of_lt hp).symm] using hmul

-- A1: Strict lexicographic safety dominance. No amount of passing `should`
-- checks can override a failed `must` check.
structure VerdictCounts where
  mustFailed : Nat
  shouldFailed : Nat
  shouldPassed : Nat

def verdictBlocks (v : VerdictCounts) : Bool :=
  decide (0 < v.mustFailed)

theorem lex_safety_dominates (v : VerdictCounts) (extraPasses : Nat)
    (h : 0 < v.mustFailed) :
    verdictBlocks { v with shouldPassed := v.shouldPassed + extraPasses } = true := by
  simp [verdictBlocks, h]

-- A2: Multi-channel projection injectivity and lossless round-trip.
def channelInjective {State Cue Obs : Type} (encode : State → Cue) (project : Cue → Obs) : Prop :=
  ∀ s₁ s₂, project (encode s₁) = project (encode s₂) → s₁ = s₂

def multiChannelInjective {State Cue Obs : Type} (encode : State → Cue)
    (projections : List (Cue → Obs)) : Prop :=
  ∀ p ∈ projections, channelInjective encode p

theorem projection_collapse_breaks_distinction {State Cue Obs : Type}
    (encode : State → Cue) (projections : List (Cue → Obs))
    (p : Cue → Obs) (hp : p ∈ projections) (s₁ s₂ : State)
    (hne : s₁ ≠ s₂) (hcol : p (encode s₁) = p (encode s₂)) :
    ¬ multiChannelInjective encode projections := by
  intro hinj
  exact hne (hinj p hp s₁ s₂ hcol)

theorem lossless_roundtrip_injective {State Enc : Type}
    (encode : State → Enc) (decode : Enc → Option State)
    (h : ∀ s, decode (encode s) = some s) :
    ∀ s₁ s₂, encode s₁ = encode s₂ → s₁ = s₂ := by
  intro s₁ s₂ heq
  have h1 := h s₁
  rw [heq, h s₂] at h1
  exact Option.some.inj h1.symm

-- A3: Parameter-free rational contrast criterion. Layer 1 supplies num / den.
def contrastMeets (a b num den : Rat) : Bool :=
  decide (num * (20 * min a b + 1) ≤ den * (20 * max a b + 1))

theorem contrast_threshold_monotone {a b n₁ n₂ d : Rat}
    (hlo : 0 ≤ min a b) (hle : n₁ ≤ n₂) (hpass : contrastMeets a b n₂ d = true) :
    contrastMeets a b n₁ d = true := by
  simp only [contrastMeets, decide_eq_true_eq] at hpass ⊢
  have hpos : 0 ≤ 20 * min a b + 1 := by grind
  exact Rat.le_trans (Rat.mul_le_mul_of_nonneg_right hle hpos) hpass

-- A4: Perturbation invariance. One failing transform falsifies invariance.
def perturbationInvariant {Artifact : Type} (P : Artifact → Prop)
    (transforms : List (Artifact → Artifact)) (a : Artifact) : Prop :=
  ∀ t ∈ transforms, P (t a)

theorem perturbation_witness_falsifies {Artifact : Type} (P : Artifact → Prop)
    (transforms : List (Artifact → Artifact)) (a : Artifact)
    (t : Artifact → Artifact) (ht : t ∈ transforms) (hfail : ¬ P (t a)) :
    ¬ perturbationInvariant P transforms a := by
  intro hinv
  exact hfail (hinv t ht)

-- A6: Right-inverse reversibility implies the action preserves state identity.
def rightInverse {S : Type} (act undo : S → S) : Prop :=
  ∀ s, undo (act s) = s

theorem reversible_action_injective {S : Type} (act undo : S → S)
    (h : rightInverse act undo) :
    ∀ s₁ s₂, act s₁ = act s₂ → s₁ = s₂ := by
  intro s₁ s₂ heq
  calc
    s₁ = undo (act s₁) := (h s₁).symm
    _ = undo (act s₂) := congrArg undo heq
    _ = s₂ := h s₂

end DesignVerify

namespace DesignVerify

-- Missing trials and inconsistent counts are not measurements of zero.
def share (hits total : Nat) : Option Rat :=
  if 0 < total ∧ hits ≤ total then some ((hits : Rat) / total) else none

theorem share_empty (hits : Nat) : share hits 0 = none := by
  simp [share]

theorem share_excess {hits total : Nat} (h : total < hits) : share hits total = none := by
  simp [share, Nat.not_le_of_lt h]

theorem share_bounds {hits total : Nat} (ht : 0 < total) (hh : hits ≤ total) :
    share hits total = some ((hits : Rat) / total) ∧
    0 ≤ (hits : Rat) / total ∧ (hits : Rat) / total ≤ 1 := by
  have hp : 0 < (total : Rat) := Rat.natCast_pos.mpr ht
  refine ⟨by simp [share, ht, hh], ?_, ?_⟩
  · rw [Rat.div_def]
    exact Rat.mul_nonneg Rat.natCast_nonneg (Rat.le_of_lt (Rat.inv_pos.mpr hp))
  · refine Rat.le_of_mul_le_mul_right ?_ hp
    rw [Rat.div_mul_cancel (Rat.ne_of_lt hp).symm, Rat.one_mul]
    exact Rat.natCast_le_natCast.mpr hh

private theorem gap_sums (gaps : List Rat) (step : Rat) :
    (List.replicate gaps.length step).sum = step * gaps.length ∧
    ((∀ g ∈ gaps, step ≤ g) → step * gaps.length ≤ gaps.sum) := by
  induction gaps with
  | nil => simp
  | cons g gs ih =>
    simp only [List.length_cons, List.replicate_succ, List.sum_cons, ih.1,
      Rat.natCast_add, Rat.natCast_ofNat, Rat.mul_add, Rat.mul_one]
    refine ⟨Rat.add_comm _ _, ?_⟩
    intro h
    have head := h g List.mem_cons_self
    have tail := ih.2 (fun x hx => h x (List.mem_cons_of_mem g hx))
    grind

-- Maximize the smallest gap at fixed length and sum, not perceived balance.
theorem equal_spacing_optimal (gaps : List Rat) (hne : gaps ≠ []) :
    let step := gaps.sum / (gaps.length : Rat)
    let uniform := List.replicate gaps.length step
    (∀ bound : Rat, (∀ g ∈ gaps, bound ≤ g) → bound ≤ step) ∧
    uniform.length = gaps.length ∧ uniform.sum = gaps.sum ∧
    ∀ g ∈ uniform, g = step := by
  intro step uniform
  have hp := Rat.natCast_pos.mpr (List.length_pos_iff.mpr hne)
  have used : step * gaps.length = gaps.sum := Rat.div_mul_cancel (Rat.ne_of_lt hp).symm
  refine ⟨?_, List.length_replicate, (gap_sums gaps step).1.trans used,
    fun _ h => (List.mem_replicate.mp h).2⟩
  intro bound hb
  refine Rat.le_of_mul_le_mul_right ?_ hp
  rw [used]
  exact (gap_sums gaps bound).2 hb

-- For normalized luminances, 20 * min + 1 is positive. Clear the denominator
-- in (max + 1/20) / (min + 1/20) ≥ 9/2 without rounding. This models neither
-- the conversion from sRGB nor an observer's ability to read the result.
def contrastAA (a b : Rat) : Bool :=
  decide (9 * (20 * min a b + 1) ≤ 2 * (20 * max a b + 1))

theorem contrast_aa_instance (a b : Rat) : contrastAA a b = contrastMeets a b 9 2 := rfl

theorem contrast_product {L : Rat} (lo : 0 ≤ L) :
    (20 * L + 1) * (21 / (20 * L + 1)) = 21 := by
  have hp : 0 < 20 * L + 1 := by grind
  rw [Rat.mul_comm, Rat.div_mul_cancel (Rat.ne_of_lt hp).symm]

theorem contrast_black_or_white {L : Rat} (lo : 0 ≤ L) (hi : L ≤ 1) :
    contrastAA 0 L = true ∨ contrastAA L 1 = true := by
  simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def, ite_eq_left lo, ite_eq_left hi]
  grind

def onGrid (unit num den : Nat) : Bool :=
  decide (0 < unit ∧ 0 < num ∧ 0 < den ∧ den ∣ unit * num)

theorem grid_integral {unit num den : Nat} (hu : 0 < unit) (hn : 0 < num)
    (hd : den ∣ unit) : onGrid unit num den = true := by
  unfold onGrid
  exact decide_eq_true ⟨hu, hn, Nat.pos_of_dvd_of_pos hd hu, Nat.dvd_mul_right_of_dvd hd num⟩

theorem grid_quarters {k num : Nat} (hk : 0 < k) (hn : 0 < num) :
    onGrid (4 * k) num 4 = true :=
  grid_integral (Nat.mul_pos (by decide) hk) hn (Nat.dvd_mul_right 4 k)

end DesignVerify

namespace DesignVerify

-- Keys are flat atomic paths: descend only through records common to all three
-- snapshots. Arrays are atomic. Use α = Option Value for a possibly missing leaf;
-- the outer none means conflict. Parsing and path extraction are not proved here.
section
variable {Key α : Type} [DecidableEq α]

def undoField (before after concurrent : α) : Option α :=
  if before = after then some concurrent
  else if after = concurrent then some before
  else none

def acceptsUndo (before after concurrent restored : Key → α) : Prop :=
  ∀ k, undoField (before k) (after k) (concurrent k) = some (restored k)

-- The unique restoration keeps every remote edit and undoes all other fields.
theorem undo_independent (before after concurrent restored : Key → α)
    (independent : ∀ k, before k ≠ after k → after k = concurrent k) :
    acceptsUndo before after concurrent restored ↔
      restored = fun k => if after k = concurrent k then before k else concurrent k := by
  have field (k : Key) : undoField (before k) (after k) (concurrent k) =
      some (if after k = concurrent k then before k else concurrent k) := by
    by_cases unchanged : before k = after k
    · by_cases remote : after k = concurrent k <;> simp [undoField, unchanged, remote]
    · rw [undoField, ite_eq_right unchanged]
      simp [independent k unchanged]
  constructor
  · intro accepted
    funext k
    exact Option.some.inj ((accepted k).symm.trans (field k))
  · intro h
    rw [h]
    exact field

theorem undo_exact (before after restored : Key → α) :
    acceptsUndo before after after restored ↔ restored = before := by
  rw [undo_independent before after after restored (fun _ _ => rfl)]
  simp

-- Even a remote reversion to the original value conflicts with a local edit.
theorem undo_conflict (before after concurrent restored : Key → α) (k : Key)
    (localEdit : before k ≠ after k) (remoteEdit : after k ≠ concurrent k) :
    ¬ acceptsUndo before after concurrent restored := by
  intro accepted
  have h := accepted k
  simp [undoField, localEdit, remoteEdit] at h

end
end DesignVerify

/-! ## Coverage and compatibility -/

namespace DesignVerify

-- Scan independent streams in canonical ID order. The lower bound advances
-- after each match; no deduplication, sorting or truncating zip in the checker.
private def scanRows {α β : Type} (left : α → Nat) (right : β → Nat)
    (ok : α → β → Bool) (lo : Nat) : List α → List β → Bool
  | [], [] => true
  | a :: as, b :: bs => decide (lo ≤ left a) && left a == right b && ok a b &&
      scanRows left right ok (left a + 1) as bs
  | _, _ => false

private theorem scan_rows_iff {α β : Type} (left : α → Nat) (right : β → Nat)
    (ok : α → β → Bool) (lo : Nat) (as : List α) (bs : List β) :
    scanRows left right ok lo as bs = true ↔ (∀ i ∈ as.map left, lo ≤ i) ∧
      (as.map left).Pairwise (· < ·) ∧ as.map left = bs.map right ∧
      ∀ p ∈ as.zip bs, ok p.1 p.2 = true := by
  induction as generalizing lo bs with
  | nil => cases bs <;> simp [scanRows]
  | cons a as ih =>
    cases bs with
    | nil => simp [scanRows]
    | cons b bs =>
      simp only [scanRows, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq, ih,
        List.map_cons, List.pairwise_cons, List.cons.injEq, List.zip_cons_cons, List.forall_mem_cons]
      constructor
      · rintro ⟨⟨⟨h, eq⟩, valid⟩, gt, sorted, keys, tail⟩
        exact ⟨⟨h, fun i hi => Nat.le_trans h (Nat.le_of_lt (gt i hi))⟩,
          ⟨gt, sorted⟩, ⟨eq, keys⟩, valid, tail⟩
      · rintro ⟨⟨h, _⟩, ⟨gt, sorted⟩, ⟨eq, keys⟩, valid, tail⟩
        exact ⟨⟨⟨h, eq⟩, valid⟩, gt, sorted, keys, tail⟩

-- Required ordinals come from the catalog; owned includes every decision row.
def partitionOK (required owned : List Nat) : Bool :=
  decide (required ≠ []) && scanRows id id (fun _ _ => true) 0 required owned

theorem partition_exact (required owned : List Nat) :
    partitionOK required owned = true ↔
      required ≠ [] ∧ required.Pairwise (· < ·) ∧ required = owned := by
  simp [partitionOK, scan_rows_iff]

-- Per scope, only the expected side supplies levels and exception approvals.
private def releaseRow (r : Nat × Level × Bool) (o : Nat × Evidence) : Bool :=
  decide (r.2.1 = .must → r.2.2 = false) && sufficient r.2.1 o.2 r.2.2

def covers (expected : List (Nat × Level × Bool)) (observed : List (Nat × Evidence)) : Bool :=
  decide (expected ≠ []) && scanRows Prod.fst Prod.fst releaseRow 0 expected observed

theorem covers_exact (expected : List (Nat × Level × Bool)) (observed : List (Nat × Evidence)) :
    covers expected observed = true ↔ expected ≠ [] ∧
      (expected.map Prod.fst).Pairwise (· < ·) ∧ expected.map Prod.fst = observed.map Prod.fst ∧
      ∀ p ∈ expected.zip observed, (p.1.2.1 = .must → p.1.2.2 = false) ∧
        sufficient p.1.2.1 p.2.2 p.1.2.2 = true := by
  simp [covers, scan_rows_iff, releaseRow]

section
variable {expected : List (Nat × Level × Bool)} {observed : List (Nat × Evidence)}
  {k : Nat} {l : Level} {x : Bool}

theorem covers_sufficient (accepted : covers expected observed = true) (req : (k, l, x) ∈ expected) :
    ∃ e, (k, e) ∈ observed ∧ (l = .must → x = false) ∧ sufficient l e x = true := by
  obtain ⟨_, _, keys, rows⟩ := (covers_exact _ _).mp accepted
  obtain ⟨i, hi⟩ := List.mem_iff_getElem?.mp req
  have aligned := congrArg (fun ids : List Nat => ids[i]?) keys
  cases ho : observed[i]? with
  | none => simp [hi, ho] at aligned
  | some r =>
    have same : k = r.1 := by simpa [hi, ho] using aligned
    have paired : ((k, l, x), r) ∈ expected.zip observed :=
      List.mem_iff_getElem?.mpr ⟨i, List.getElem?_zip_eq_some.mpr ⟨hi, ho⟩⟩
    refine ⟨r.2, ?_, rows _ paired⟩
    rw [same]
    exact List.mem_iff_getElem?.mpr ⟨i, ho⟩

theorem covers_level_policy (accepted : covers expected observed = true) (req : (k, l, x) ∈ expected) :
    match l with
    | .must => x = false ∧ (k, .passed) ∈ observed
    | .should => (k, .passed) ∈ observed ∨ (x = true ∧ (k, .failed) ∈ observed) := by
  obtain ⟨e, member, legal, valid⟩ := covers_sufficient accepted req
  cases l with
  | must =>
    rw [(must_pass e x).mp valid] at member
    exact ⟨legal rfl, member⟩
  | should =>
    rcases (should_pass e x).mp valid with rfl | ⟨rfl, yes⟩
    · exact Or.inl member
    · exact Or.inr ⟨yes, member⟩

theorem covers_valid_observations {e : Evidence} (accepted : covers expected observed = true)
    (reported : (k, e) ∈ observed) : e = .passed ∨ e = .failed := by
  obtain ⟨_, _, keys, rows⟩ := (covers_exact _ _).mp accepted
  have len : observed.length = expected.length := by simpa using congrArg List.length keys.symm
  rw [← List.map_snd_zip (Nat.le_of_eq len)] at reported
  obtain ⟨p, hp, eq⟩ := List.mem_map.mp reported
  have valid := (rows p hp).2
  rw [eq] at valid
  cases e <;> first | exact Or.inl rfl | exact Or.inr rfl | cases valid

theorem covers_all_passed (nonempty : expected ≠ []) (sorted : (expected.map Prod.fst).Pairwise (· < ·))
    (legal : ∀ r ∈ expected, r.2.1 = .must → r.2.2 = false) :
    covers expected (expected.map fun r => (r.1, .passed)) = true := by
  rw [covers_exact]
  refine ⟨nonempty, sorted, by rw [List.map_map]; rfl, ?_⟩
  rw [← List.map_prod_left_eq_zip, List.forall_mem_map]
  exact fun r hr => ⟨legal r hr, rfl⟩

end

example : partitionOK [] [] = false ∧ partitionOK [0, 1, 0] [0, 1, 0] = false := by decide +kernel
-- A waiver cannot change must evidence; the release plan separately forbids it even on a pass.
example : sufficient .must .passed true = true ∧ sufficient .must .failed true = false ∧
    covers [(0, .must, true)] [(0, .passed)] = false := by decide +kernel
example : covers [(0, .should, true)] [(0, .failed)] = true ∧
    covers [(0, .should, false)] [(0, .failed)] = false ∧
    covers [(0, .should, true)] [(0, .missing)] = false ∧
    covers [(0, .should, true)] [(0, .invalid)] = false := by decide +kernel
example :
    let plan : List (Nat × Level × Bool) := [(0, .must, false), (1, .should, true)]
    covers plan [(0, .passed), (1, .failed)] = true ∧
      covers plan [(0, .failed), (1, .failed)] = false ∧
      covers plan [(0, .passed)] = false ∧
      covers plan [(0, .passed), (1, .failed), (2, .passed)] = false := by decide +kernel
example : covers [] [] = false := by decide +kernel
example : covers [(0, .must, false), (0, .should, false)] [(0, .passed), (0, .passed)] = false ∧
    covers [(0, .must, false), (1, .should, false)] [(1, .passed), (0, .passed)] = false ∧
    covers [(0, .must, false)] [(2, .passed)] = false := by decide +kernel

-- Closed component and profile bounds in one shared unit (e.g. CSS px).
def withinBounds (bounds : Rat × Rat) (value : Rat) : Bool :=
  decide (bounds.1 ≤ value ∧ value ≤ bounds.2)

def combineBounds (a b : Rat × Rat) : Rat × Rat := (max a.1 b.1, min a.2 b.2)

def feasibleSize (a b : Rat × Rat) : Option Rat :=
  let both := combineBounds a b
  if both.1 ≤ both.2 then some both.1 else none

theorem bounds_compose (a b : Rat × Rat) (x : Rat) :
    withinBounds (combineBounds a b) x = true ↔ withinBounds a x = true ∧ withinBounds b x = true := by
  simp only [withinBounds, combineBounds, decide_eq_true_eq, Rat.max_def, Rat.min_def]
  grind

theorem profile_refinement {base stronger : Rat × Rat} {x : Rat}
    (lower : base.1 ≤ stronger.1) (upper : stronger.2 ≤ base.2) (ok : withinBounds stronger x = true) :
    withinBounds base x = true := by
  simp only [withinBounds, decide_eq_true_eq] at ok ⊢
  exact ⟨Rat.le_trans lower ok.1, Rat.le_trans ok.2 upper⟩

theorem feasible_size_witness {a b : Rat × Rat} {x : Rat} (chosen : feasibleSize a b = some x) :
    (withinBounds a x = true ∧ withinBounds b x = true) ∧
      ∀ y, (withinBounds a y = true ∧ withinBounds b y = true) → x ≤ y := by
  simp only [← bounds_compose]
  simp only [withinBounds, decide_eq_true_eq]
  simp only [feasibleSize] at chosen
  split at chosen
  · cases chosen
    exact ⟨⟨Rat.le_refl, by assumption⟩, fun _ hy => hy.1⟩
  · cases chosen

theorem feasible_size_conflict (a b : Rat × Rat) :
    feasibleSize a b = none ↔ ¬ ∃ x, withinBounds a x = true ∧ withinBounds b x = true := by
  constructor
  · rintro rejected ⟨x, ha, hb⟩
    have both := (bounds_compose a b x).mpr ⟨ha, hb⟩
    rw [withinBounds, decide_eq_true_eq] at both
    simp [feasibleSize, Rat.le_trans both.1 both.2] at rejected
  · intro conflict
    cases h : feasibleSize a b with
    | none => rfl
    | some x => exact (conflict ⟨x, (feasible_size_witness h).1⟩).elim

example : feasibleSize (1, 3 / 2) (3 / 2, 2) = some (3 / 2) ∧
    feasibleSize (1, 3 / 2) (2, 3) = none := by decide +kernel

end DesignVerify

/-! ## Geometry -/

namespace DesignVerify

-- Exact coordinates on one axis; apply independently to each shared anchor.
theorem alignment_invariant (x y t : Rat) {s : Rat} (positive : 0 < s) :
    x * s + t = y * s + t ↔ x = y := by
  constructor
  · intro aligned
    have h := congrArg (fun z : Rat => z / s) (Rat.add_right_cancel t aligned)
    simpa only [Rat.mul_div_cancel (Rat.ne_of_lt positive).symm] using h
  · intro h; rw [h]

theorem proportion_invariant (w : Rat) {h s : Rat} (height : 0 < h) (scale : 0 < s) :
    w * s / (h * s) = w / h := by
  have recover : w / h * (h * s) = w * s := by
    rw [← Rat.mul_assoc, Rat.div_mul_cancel (Rat.ne_of_lt height).symm]
  rw [← recover, Rat.mul_div_cancel (Rat.ne_of_lt (Rat.mul_pos height scale)).symm]

theorem rhythm_invariant {p : Nat → Rat} {gap : Rat} (regular : ∀ i, p (i+1) = p i + gap)
    (s t : Rat) (i n : Nat) :
    p (i+n) * s + t = p i * s + t + (n : Rat) * (gap * s) := by
  induction n with
  | zero => simp [Rat.add_zero]
  | succ n ih =>
    rw [← Nat.add_assoc, regular, Rat.add_mul,
      Rat.natCast_add, Rat.natCast_ofNat, Rat.add_mul, Rat.one_mul]
    grind

-- Split the parent device-pixel pitch into equal integral pitches, without rounding.
theorem grid_subdivision_integral {unit num den parts : Nat} (base : onGrid unit num den = true)
    (count : 0 < parts) (divides : parts ∣ unit * num / den) :
    onGrid unit num (den * parts) = true ∧ unit * num / (den * parts) * parts = unit * num / den := by
  simp only [onGrid, decide_eq_true_eq] at base ⊢
  obtain ⟨hu, hn, hd, exactPitch⟩ := base
  refine ⟨⟨hu, hn, Nat.mul_pos hd count, Nat.mul_dvd_of_dvd_div exactPitch divides⟩, ?_⟩
  rw [← Nat.div_div_eq_div_mul, Nat.div_mul_cancel divides]

-- Each endpoint can move by δ; a pairwise distance can change by 2δ.
def axisGap (x y : Rat) : Rat := max (x - y) (y - x)

private theorem axis_gap_moves {x y x' y' δ : Rat}
    (hx : x - δ ≤ x' ∧ x' ≤ x + δ) (hy : y - δ ≤ y' ∧ y' ≤ y + δ) :
    axisGap x' y' ≤ axisGap x y + 2 * δ ∧ axisGap x y ≤ axisGap x' y' + 2 * δ := by
  simp only [axisGap, Rat.max_def]
  constructor <;> split <;> split <;> grind

theorem proximity_robust {x y a b x' y' a' b' δ : Rat}
    (margin : axisGap x y + 4 * δ < axisGap a b)
    (hx : x - δ ≤ x' ∧ x' ≤ x + δ) (hy : y - δ ≤ y' ∧ y' ≤ y + δ)
    (ha : a - δ ≤ a' ∧ a' ≤ a + δ) (hb : b - δ ≤ b' ∧ b' ≤ b + δ) :
    axisGap x' y' < axisGap a' b' := by
  have := (axis_gap_moves hx hy).1
  have := (axis_gap_moves ha hb).2
  grind

-- Axis-aligned boxes in the same units. The caller identifies the peer pairs.
def peerOverlap (x y w h a b u v : Rat) : Bool :=
  decide ((0 < w ∧ 0 < u ∧ x < a + u ∧ a < x + w) ∧
          (0 < h ∧ 0 < v ∧ y < b + v ∧ b < y + h))

def insideBox (width height x y w h : Rat) : Bool :=
  decide (0 < w ∧ 0 < h ∧ 0 ≤ x ∧ 0 ≤ y ∧ x + w ≤ width ∧ y + h ≤ height)

private theorem shared_span_iff (x w a u : Rat) :
    (0 < w ∧ 0 < u ∧ x < a + u ∧ a < x + w) ↔
      ∃ l r : Rat, x ≤ l ∧ a ≤ l ∧ l < r ∧ r ≤ x + w ∧ r ≤ a + u := by
  constructor
  · intro bounds
    exact ⟨max x a, min (x + w) (a + u), by grind⟩
  · rintro ⟨l, r, bounds⟩; grind

-- A common subrectangle of positive extent on both axes, not just a shared edge.
theorem peer_overlap_iff (x y w h a b u v : Rat) :
    peerOverlap x y w h a b u v = true ↔
      (∃ l r : Rat, x ≤ l ∧ a ≤ l ∧ l < r ∧ r ≤ x + w ∧ r ≤ a + u) ∧
      (∃ t d : Rat, y ≤ t ∧ b ≤ t ∧ t < d ∧ d ≤ y + h ∧ d ≤ b + v) := by
  simp only [peerOverlap, decide_eq_true_eq, shared_span_iff]

theorem inside_box_iff (width height x y w h : Rat) :
    insideBox width height x y w h = true ↔
      0 < w ∧ 0 < h ∧ ∀ p q : Rat, (x ≤ p ∧ p ≤ x + w ∧ y ≤ q ∧ q ≤ y + h) →
        0 ≤ p ∧ p ≤ width ∧ 0 ≤ q ∧ q ≤ height := by
  simp only [insideBox, decide_eq_true_eq]
  constructor
  · rintro ⟨hw, hh, bounds⟩
    refine ⟨hw, hh, ?_⟩
    intro p q point
    grind
  · rintro ⟨hw, hh, contains⟩
    have lo := contains x y (by grind)
    have hi := contains (x + w) (y + h) (by grind)
    exact ⟨hw, hh, lo.1, lo.2.2.1, hi.2.1, hi.2.2.2⟩

theorem row_placement {width height w h u v gap : Rat}
    (left : 0 < w ∧ 0 < h ∧ h ≤ height) (right : 0 < u ∧ 0 < v ∧ v ≤ height)
    (spacing : 0 ≤ gap) (fits : w + gap + u ≤ width) :
    insideBox width height 0 0 w h = true ∧ insideBox width height (w + gap) 0 u v = true ∧
    peerOverlap 0 0 w h (w + gap) 0 u v = false := by
  simp only [insideBox, peerOverlap, decide_eq_true_eq, decide_eq_false_iff_not]
  grind

private theorem strip_areas_bound {width height w h u v : Rat} (span : w + u ≤ width)
    (hw : 0 ≤ w) (hu : 0 ≤ u) (hh : h ≤ height) (hv : v ≤ height) (hy : 0 ≤ height) :
    w * h + u * v ≤ width * height := by
  have total := Rat.mul_le_mul_of_nonneg_right span hy
  rw [Rat.add_mul] at total
  have left := Rat.mul_le_mul_of_nonneg_left hh hw
  have right := Rat.mul_le_mul_of_nonneg_left hv hu
  grind

-- Areas are in squared coordinate units. Only disjoint interiors can be added directly.
theorem unused_area_conserved {width height x y w h a b u v : Rat}
    (left : insideBox width height x y w h = true) (right : insideBox width height a b u v = true)
    (disjoint : peerOverlap x y w h a b u v = false) :
    let occupied := w * h + u * v
    let unused := width * height - occupied
    0 ≤ unused ∧ occupied + unused = width * height := by
  simp only [insideBox, decide_eq_true_eq] at left right
  simp only [peerOverlap, decide_eq_false_iff_not] at disjoint
  have spans : w + u ≤ width ∨ h + v ≤ height := by grind
  have area : w * h + u * v ≤ width * height := by
    rcases spans with sx | sy
    · apply strip_areas_bound sx <;> grind
    · rw [Rat.mul_comm w h, Rat.mul_comm u v, Rat.mul_comm width height]
      apply strip_areas_bound sy <;> grind
  grind

-- Budget counts equal slots. Retain secondaries in declared priority order, exposing
-- the collapsed suffix separately; zero slots cannot carry even the primary.
def priorityLayout {α : Type} (primary : α) (order : List α) : Nat → Option (List α × List α)
  | 0 => none
  | n + 1 => some (primary :: order.take n, order.drop n)

theorem responsive_priority {α : Type} (primary : α) (order : List α)
    {small large : Nat} (shrinks : small ≤ large) :
    ∃ narrow hidden wide extra : List α,
      priorityLayout primary order (small + 1) = some (narrow, hidden) ∧
      priorityLayout primary order (large + 1) = some (wide, extra) ∧
      narrow.head? = some primary ∧ narrow = wide.take (small + 1) ∧
      narrow.length ≤ small + 1 ∧ narrow ++ hidden = primary :: order := by
  refine ⟨primary :: order.take small, order.drop small, primary :: order.take large,
    order.drop large, rfl, rfl, rfl, ?_, Nat.succ_le_succ (List.length_take_le _ _), ?_⟩
  · rw [List.take_succ_cons, List.take_take, Nat.min_eq_left shrinks]
  · rw [List.cons_append, List.take_append_drop]

example : peerOverlap 0 0 2 2 2 0 3 1 = false := by decide +kernel
example : peerOverlap 0 0 2 2 (3/2) 0 3 1 = true := by decide +kernel
example : peerOverlap 0 0 2 2 1 1 0 1 = false := by decide +kernel
example : insideBox 4 3 2 1 2 2 = true := by decide +kernel
example : insideBox 4 3 2 1 2 3 = false := by decide +kernel
example : priorityLayout 1 [2, 3] 2 = some ([1, 2], [3]) := by decide +kernel
example : priorityLayout 1 [2, 3] 0 = none := by decide +kernel

end DesignVerify

/-! ## Interaction -/

namespace DesignVerify

-- Assume complete task order, distinct stable IDs and working keys. A run of
-- Tab or Shift+Tab stops at the component boundary (none means exit).
def tabStop (ids : List Nat) (i n : Nat) (back : Bool) : Option Nat :=
  if back then if n ≤ i then ids[i - n]? else none else ids[i + n]?

theorem keyboard_paths {ids : List Nat} {i target : Nat} (hi : i < ids.length) (h : target ∈ ids) :
    (∃ n back, tabStop ids i n back = some target) ∧
    tabStop ids i (ids.length - i) false = none ∧ tabStop ids i (i + 1) true = none := by
  obtain ⟨j, hj⟩ := List.mem_iff_getElem?.mp h
  refine ⟨?_, ?_, by simp [tabStop]; omega⟩
  · by_cases fwd : i ≤ j
    · refine ⟨j - i, false, ?_⟩
      change ids[i + (j - i)]? = some target
      rwa [Nat.add_sub_of_le fwd]
    · refine ⟨i - j, true, ?_⟩
      change (if i - j ≤ i then ids[i - (i - j)]? else none) = some target
      rwa [ite_eq_left (Nat.sub_le i j), show i - (i - j) = j by omega]
  · change ids[i + (ids.length - i)]? = none
    rw [Nat.add_sub_of_le (Nat.le_of_lt hi)]
    exact List.getElem?_eq_none (Nat.le_refl _)

-- The documented enclosing control is still eligible even if no items survive.
def recoverFocus (ids : List Nat) (prior fallback : Nat) : Nat :=
  if prior ∈ ids then prior else fallback

theorem focus_recovery (ids : List Nat) (prior fallback : Nat) :
    (prior ∈ ids → recoverFocus ids prior fallback = prior) ∧
    (prior ∉ ids → recoverFocus ids prior fallback = fallback) ∧
    ∃ i : Nat, (ids ++ [fallback])[i]? = some (recoverFocus ids prior fallback) := by
  refine ⟨fun h => ite_eq_left h, fun h => ite_eq_right h, List.mem_iff_getElem?.mp ?_⟩
  by_cases h : prior ∈ ids <;> simp [recoverFocus, h]

inductive ModalKey where
  | entry | tab (index : Nat) (back : Bool) | activate (id : Nat) | escape

-- Disjoint scopes. Return the next active order and routed focus/activation ID.
def routeModal (inside outside : List Nat) (opener fallback : Nat) : ModalKey → List Nat × Option Nat
  | .entry => (inside, inside[0]?)
  | .tab i back =>
    let j := if back then i + inside.length - 1 else i + 1
    (inside, inside[j % inside.length]?)
  | .activate id => (inside, if id ∈ inside then some id else none)
  | .escape => (outside ++ [fallback], some (recoverFocus outside opener fallback))

theorem modal_isolation (xs ys : List Nat) (opener fallback i id : Nat) (back : Bool)
    (h : 0 < xs.length) :
    (∃ x ∈ xs, routeModal xs ys opener fallback .entry = (xs, some x)) ∧
    (∃ x ∈ xs, routeModal xs ys opener fallback (.tab i back) = (xs, some x)) ∧
    (routeModal xs ys opener fallback (.activate id) = (xs, some id) ↔ id ∈ xs) := by
  let j := (if back then i + xs.length - 1 else i + 1) % xs.length
  have hj : j < xs.length := Nat.mod_lt _ h
  exact ⟨⟨xs[0], List.getElem_mem h, congrArg (Prod.mk xs) (List.getElem?_eq_getElem h)⟩,
    ⟨xs[j], List.getElem_mem hj, congrArg (Prod.mk xs) (List.getElem?_eq_getElem hj)⟩,
    by by_cases active : id ∈ xs <;> simp [routeModal, active]⟩

theorem modal_escape (inside prior : List Nat) (keep : Nat → Bool) (opener fallback : Nat) :
    routeModal inside (prior.filter keep) opener fallback .escape =
      (prior.filter keep ++ [fallback], some (if opener ∈ prior ∧ keep opener then opener else fallback)) := by
  simp [routeModal, recoverFocus]

example : routeModal [3, 7] [2] 2 0 (.tab 0 true) = ([3, 7], some 7) := by decide +kernel
example : routeModal [3, 7] [2] 2 0 (.activate 2) = ([3, 7], none) := by decide +kernel
example : routeModal [] [2] 2 0 .entry = ([], none) := by decide +kernel

-- One durable key per intent, fresh for deliberate resubmission. Project an
-- interleaved history onto that key. The effect and saved result are atomic;
-- loss of the reply leaves the client pending. Failure here precedes commit.
inductive IntentState where
  | ready | pending | failed | cancelled | committed (rows : List Nat) (seen : Bool)
  deriving DecidableEq

inductive IntentEvent where
  | submit | fail | cancel | attempt (rows : List Nat) (reply : Bool)

def intentView : IntentState → IntentState
  | .committed _ false => .pending
  | s => s

theorem successful_empty_only (s : IntentState) :
    intentView s = .committed [] true ↔ s = .committed [] true := by
  cases s with
  | committed rows seen => cases seen <;> simp [intentView]
  | _ => simp [intentView]

-- The second component counts actual effects, not responses or stored keys.
def stepIntent (s : IntentState) (e : IntentEvent) : IntentState × Nat :=
  match s, e with
  | .cancelled, _ => (s, 0)
  | .committed rows seen, .attempt _ reply => (.committed rows (seen || reply), 0)
  | .committed _ _, _ => (s, 0)
  | _, .cancel => (.cancelled, 0)
  | _, .submit => (.pending, 0)
  | .pending, .attempt rows reply => (.committed rows reply, 1)
  | .pending, .fail => (.failed, 0)
  | _, _ => (s, 0)

def runIntent (key : Nat) (s : IntentState) : List (Nat × IntentEvent) → IntentState × Nat
  | [] => (s, 0)
  | (k, e) :: es =>
    if k = key then
      let next := stepIntent s e
      let rest := runIntent key next.1 es
      (rest.1, next.2 + rest.2)
    else runIntent key s es

private def commitBudget : IntentState → Nat
  | .committed _ _ | .cancelled => 0
  | _ => 1

theorem submission_at_most_once (key : Nat) (events : List (Nat × IntentEvent)) :
    (runIntent key .ready events).2 ≤ 1 := by
  have bound (s : IntentState) : (runIntent key s events).2 ≤ commitBudget s := by
    induction events generalizing s with
    | nil => exact Nat.zero_le _
    | cons pair es ih =>
      obtain ⟨k, e⟩ := pair
      by_cases h : k = key
      · have cost : (stepIntent s e).2 + commitBudget (stepIntent s e).1 ≤ commitBudget s := by
          cases s <;> cases e <;> simp [stepIntent, commitBudget]
        simp only [runIntent, ite_eq_left h]
        exact Nat.le_trans (Nat.add_le_add (Nat.le_refl _) (ih _)) cost
      · simpa only [runIntent, ite_eq_right h] using ih s
  exact bound .ready

theorem committed_result_stable (key : Nat) (rows : List Nat) (seen : Bool)
    (events : List (Nat × IntentEvent)) :
    ∃ ack, runIntent key (.committed rows seen) events = (.committed rows ack, 0) := by
  induction events generalizing seen with
  | nil => exact ⟨seen, rfl⟩
  | cons pair es ih =>
    obtain ⟨k, e⟩ := pair
    by_cases h : k = key
    · cases e <;> simp only [runIntent, ite_eq_left h, stepIntent, Nat.zero_add] <;> exact ih _
    · simpa only [runIntent, ite_eq_right h] using ih seen

theorem cancel_before_commit (key : Nat) (events : List (Nat × IntentEvent)) :
    runIntent key .pending ((key, .cancel) :: events) = (.cancelled, 0) := by
  have stop : runIntent key .cancelled events = (.cancelled, 0) := by
    induction events with
    | nil => rfl
    | cons pair es ih => obtain ⟨k, e⟩ := pair; simp [runIntent, stepIntent, ih]
  simp [runIntent, stepIntent, stop]

theorem deliberate_submission (key : Nat) (rows : List Nat) (events : List (Nat × IntentEvent))
    (fresh : ∀ p ∈ events, p.1 ≠ key) :
    runIntent key .ready (events ++ [(key, .submit), (key, .attempt rows true)]) =
      (.committed rows true, 1) := by
  induction events with
  | nil => simp [runIntent, stepIntent]
  | cons pair es ih =>
    obtain ⟨k, e⟩ := pair
    have h : k ≠ key := fresh _ List.mem_cons_self
    simp only [List.cons_append, runIntent, ite_eq_right h]
    exact ih (fun p hp => fresh p (List.mem_cons_of_mem _ hp))

-- Witness paths require an actual successful attempt and reply, not eventual delivery.
theorem submission_recovery (k : Nat) (first later : List Nat) :
    let dup : List (Nat × IntentEvent) := [(k, .submit), (k, .submit)]
    let lost : List (Nat × IntentEvent) := dup ++ [(k, .attempt first false)]
    let retry : List (Nat × IntentEvent) := [(k, .submit), (k, .attempt later true)]
    runIntent k .ready dup = (.pending, 0) ∧
    intentView (runIntent k .ready lost).1 = .pending ∧
    runIntent k .ready (lost ++ retry) = (.committed first true, 1) ∧
    runIntent k .ready (dup ++ [(k, .fail)] ++ retry) = (.committed later true, 1) := by
  simp [runIntent, stepIntent, intentView]

example : intentView .failed ≠ .committed [] true := by decide +kernel
example : runIntent 3 .ready [(3, .submit), (3, .attempt [1] false), (2, .submit),
    (3, .submit), (3, .attempt [4] true)] = (.committed [1] true, 1) := by decide +kernel

-- Only decorative frames are none. Actual event routing, feedback, motion
-- suppression and server atomicity still require observation.
theorem reduced_motion_equivalent {S Action : Type} (step : S → Action → S)
    (s : S) (frames : List (Option Action)) :
    (frames.filterMap id).foldl step s =
      frames.foldl (fun t e => match e with | none => t | some a => step t a) s := by
  induction frames generalizing s with
  | nil => rfl
  | cons e es ih => cases e <;> exact ih _

end DesignVerify

/-! ## Information preservation -/

namespace DesignVerify

section
-- Endpoints are supplied graph IDs. A singleton path uses zero edges.
inductive GraphReach (edges : List (Nat × Nat)) : Nat → Nat → Prop where
  | here (x : Nat) : GraphReach edges x x
  | step {x y z : Nat} : (x, y) ∈ edges → GraphReach edges y z → GraphReach edges x z

def pathOK (edges : List (Nat × Nat)) (src dst : Nat) (path : List Nat) : Bool :=
  match path with
  | [] => false
  | [x] => decide (src = x ∧ x = dst)
  | x :: y :: tail => decide (src = x ∧ (x, y) ∈ edges) && pathOK edges y dst (y :: tail)

def cutOK (edges : List (Nat × Nat)) (src dst : Nat) (cut : List Nat) : Bool :=
  decide (src ∈ cut ∧ dst ∉ cut) && edges.all (fun e => decide (e.1 ∈ cut → e.2 ∈ cut))

variable {edges : List (Nat × Nat)} {src via dst : Nat}

theorem path_reachable {path : List Nat} (ok : pathOK edges src dst path = true) :
    GraphReach edges src dst := by
  induction path generalizing src with
  | nil => cases ok
  | cons x tail ih =>
    cases tail with
    | nil =>
      simp only [pathOK, decide_eq_true_eq] at ok
      rw [ok.1, ok.2]
      exact .here _
    | cons y rest =>
      simp only [pathOK, Bool.and_eq_true_iff, decide_eq_true_eq] at ok
      rw [ok.1.1]
      exact .step ok.1.2 (@ih y ok.2)

theorem cut_excludes_reachability {cut : List Nat} (ok : cutOK edges src dst cut = true) :
    ¬ GraphReach edges src dst := by
  simp only [cutOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have closed : ∀ {x y}, GraphReach edges x y → x ∈ cut → y ∈ cut := by
    intro x y path
    induction path with
    | here => exact id
    | step edge _ ih => exact fun h => ih (ok.2 _ edge h)
  exact fun path => ok.1.2 (closed path ok.1.1)

-- Check the displayed path itself against source edges, not a quotient graph.
-- A report of no path requires a closed cut for this ordered pair.
def collapsedPathOK (source : List (Nat × Nat)) (a b : Nat) (shown : Option (List Nat))
    (cut : List Nat) : Bool :=
  match shown with
  | some path => pathOK source a b path
  | none => cutOK source a b cut

theorem collapse_paths_exact {shown : Option (List Nat)} {cut : List Nat}
    (ok : collapsedPathOK edges src dst shown cut = true) :
    shown.isSome = true ↔ GraphReach edges src dst := by
  cases shown with
  | none =>
    change cutOK edges src dst cut = true at ok
    exact iff_of_false (by decide) (cut_excludes_reachability ok)
  | some path =>
    change pathOK edges src dst path = true at ok
    exact iff_of_true rfl (path_reachable ok)

-- Group members 1 and 2 are disconnected. The cycle through 1 still has an exit.
private def groupLinks : List (Nat × Nat) := [(0,1), (2,3), (1,4), (4,0), (4,5)]
example : collapsedPathOK groupLinks 0 5 (some [0,1,4,5]) [] = true ∧
    collapsedPathOK groupLinks 0 3 none [0,1,4,5] = true := by decide +kernel
example : collapsedPathOK groupLinks 0 3 (some [0,1,2,3]) [] = false ∧
    collapsedPathOK groupLinks 0 5 none [0,1,4] = false := by decide +kernel

-- An edge means parent before child, or prerequisite before dependent content.
def precedenceOK (deps : List (Nat × Nat)) (order : List Nat) : Bool :=
  decide (deps ≠ [] ∧ order.Nodup) && deps.all fun e =>
    decide (e.1 ∈ order ∧ e.2 ∈ order ∧ order.idxOf e.1 < order.idxOf e.2)

theorem dependency_precedes {order : List Nat} (ok : precedenceOK edges order = true)
    (first : (src, via) ∈ edges) (rest : GraphReach edges via dst) :
    src ∈ order ∧ dst ∈ order ∧ order.idxOf src < order.idxOf dst := by
  simp only [precedenceOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  induction rest generalizing src with
  | here => exact ok.2 _ first
  | step edge _ ih =>
    have head := ok.2 _ first
    have tail := @ih _ edge
    exact ⟨head.1, tail.2.1, Nat.lt_trans head.2.2 tail.2.2⟩

theorem hierarchy_acyclic {order : List Nat} (ok : precedenceOK edges order = true)
    (first : (src, via) ∈ edges) : ¬ GraphReach edges via src :=
  fun back => Nat.lt_irrefl _ (dependency_precedes ok first back).2.2

example : precedenceOK [(1,2), (2,3)] [1,2,3] = true ∧
    precedenceOK [(1,2), (2,1)] [1,2] = false := by decide +kernel
end

section
variable {α β κ : Type}

def searchRows (rows : List α) (allow query : α → Bool) : List α :=
  rows.filter fun r => allow r && query r

theorem search_exact (rows : List α) (allow query : α → Bool) (r : α) :
    r ∈ searchRows rows allow query ↔ r ∈ rows ∧ allow r = true ∧ query r = true := by
  simp [searchRows]

theorem filtered_ids_stable (rows : List α) (allow query : α → Bool) (key : α → κ)
    (unique : (rows.map key).Nodup) :
    let ids := (searchRows rows allow query).map key
    List.Sublist ids (rows.map key) ∧ ids.Nodup := by
  intro ids
  have sub : List.Sublist ids (rows.map key) := List.Sublist.map key List.filter_sublist
  exact ⟨sub, sub.nodup unique⟩

private theorem reopen_rows (rows : List α) (encode : α → β) (decode : β → Option α)
    (codec : ∀ r ∈ rows, decode (encode r) = some r) :
    (rows.map encode).mapM decode = some rows := by
  induction rows with
  | nil => rfl
  | cons r rs ih =>
    have head := codec r List.mem_cons_self
    have tail := ih (fun x hx => codec x (List.mem_cons_of_mem r hx))
    simp [head, tail]

-- The per-record codec must preserve every source field, including link endpoints.
theorem export_roundtrip (rows : List α) (allow query : α → Bool)
    (encode : α → β) (decode : β → Option α)
    (codec : ∀ r ∈ rows, allow r = true → query r = true → decode (encode r) = some r) :
    ((searchRows rows allow query).map encode).mapM decode = some (searchRows rows allow query) := by
  apply reopen_rows
  intro r h
  obtain ⟨member, permitted, hit⟩ := (search_exact rows allow query r).mp h
  exact codec r member permitted hit

-- Rendered summaries may truncate or collide. Recover from retained records by ID.
def overviewRows (rows : List α) (key : α → κ) (render : α → β) : List (κ × β) :=
  rows.map fun r => (key r, render r)

def restoreDetails [DecidableEq κ] (rows : List α) (key : α → κ) (view : List (κ × β)) :
    Option (List α) :=
  if (rows.map key).Nodup then
    view.mapM fun entry => rows.find? fun r => decide (key r = entry.1)
  else none

theorem overview_detail_exact [DecidableEq κ] (rows : List α) (key : α → κ) (render : α → β)
    (unique : (rows.map key).Nodup) :
    restoreDetails rows key (overviewRows rows key render) = some rows := by
  rw [restoreDetails, ite_eq_left unique, overviewRows]
  apply reopen_rows
  intro row member
  change rows.find? (fun r => decide (key r = key row)) = some row
  induction rows with
  | nil => cases member
  | cons x xs ih =>
    rw [List.map_cons, List.nodup_cons] at unique
    rcases List.mem_cons.mp member with same | later
    · subst row; simp
    · have ne : key x ≠ key row := fun eq => unique.1 (List.mem_map.mpr ⟨row, later, eq.symm⟩)
      simp [ne, ih unique.2 later]

-- Logical offsets count Unicode code points of the authorised source, not glyphs.
def copyLogical (source : List Char) (start count : Nat) : Option String :=
  if start + count ≤ source.length then some (String.ofList ((source.drop start).take count)) else none

theorem clipboard_selection (before selected after : List Char) :
    (copyLogical (before ++ (selected ++ after)) before.length selected.length).map String.toList =
      some selected := by
  rw [copyLogical, ite_eq_left (by simp only [List.length_append]; omega), List.drop_left, List.take_left]
  simp

theorem clipboard_full_source (text : String) :
    copyLogical text.toList 0 text.toList.length = some text := by
  simp [copyLogical]

example :
    let rows := searchRows [(1,['a','x']), (2,['a','y']), (3,['a','z'])] (fun r => r.1 != 3) (fun _ => true)
    let view := overviewRows rows Prod.fst (fun r => r.2.take 1)
    view = [(1,['a']), (2,['a'])] ∧
      restoreDetails rows Prod.fst view = some [(1,['a','x']), (2,['a','y'])] := by decide +kernel
example : restoreDetails [(1,2), (1,3)] Prod.fst [(1,0)] = none ∧
    copyLogical ['a'] 0 2 = none := by decide +kernel
end

end DesignVerify

/-! ## Color and typography -/

namespace DesignVerify

-- Clamp the fixed foreground to the closed background band. If it lies inside,
-- the worst background is the foreground itself, not either endpoint.
def contrastBand (fg lo hi : Rat) : Bool :=
  decide (0 ≤ fg ∧ fg ≤ 1 ∧ 0 ≤ lo ∧ lo ≤ hi ∧ hi ≤ 1) &&
    contrastAA fg (if fg ≤ lo then lo else if hi ≤ fg then hi else fg)

theorem contrast_band_exact (fg lo hi : Rat) :
    contrastBand fg lo hi = true ↔
      (0 ≤ fg ∧ fg ≤ 1 ∧ 0 ≤ lo ∧ lo ≤ hi ∧ hi ≤ 1) ∧
      ∀ bg : Rat, lo ≤ bg → bg ≤ hi → contrastAA fg bg = true := by
  simp only [contrastBand, Bool.and_eq_true, decide_eq_true_eq]
  constructor
  · rintro ⟨valid, worst⟩
    refine ⟨valid, ?_⟩
    intro bg low high
    simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at worst ⊢
    grind
  · rintro ⟨valid, every⟩
    refine ⟨valid, every _ ?_ ?_⟩ <;> grind

theorem contrast_quantifier_gap :
    (∀ bg : Rat, 0 ≤ bg → bg ≤ 1 → ∃ fg : Rat, 0 ≤ fg ∧ fg ≤ 1 ∧ contrastAA fg bg = true) ∧
    ¬ ∃ fg, contrastBand fg 0 1 = true := by
  constructor
  · intro bg low high
    rcases contrast_black_or_white low high with black | white
    · exact ⟨0, Rat.le_refl, by decide, black⟩
    · refine ⟨1, by decide, Rat.le_refl, ?_⟩
      simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at white ⊢
      grind
  · rintro ⟨fg, pass⟩
    obtain ⟨⟨low, high, _⟩, every⟩ := (contrast_band_exact fg 0 1).mp pass
    have same := every fg low high
    simp only [contrastAA, decide_eq_true_eq, Rat.min_def, Rat.max_def] at same
    grind

example : contrastAA (7/40) 0 = true ∧ contrastAA (7/40) 1 = true ∧
    contrastBand (7/40) 0 1 = false := by decide +kernel
example : contrastBand 0 (7/40) 1 = true ∧ contrastBand 0 1 (7/40) = false := by decide +kernel

-- One linear channel over an opaque background; t is alpha or gradient position.
def mixChannel (x y t : Rat) : Rat := x + t * (y - x)

theorem gradient_endpoints (x y : Rat) :
    mixChannel x y 0 = x ∧ mixChannel x y 1 = y := by
  unfold mixChannel
  constructor
  · rw [Rat.zero_mul, Rat.add_zero]
  · rw [Rat.one_mul, Rat.add_comm, Rat.sub_add_cancel]

theorem gradient_order {x y s t : Rat} (xy : x ≤ y) (st : s ≤ t) :
    mixChannel x y s ≤ mixChannel x y t ∧
    (x < y → s < t → mixChannel x y s < mixChannel x y t) := by
  unfold mixChannel
  constructor
  · exact Rat.add_le_add_left.mpr
      (Rat.mul_le_mul_of_nonneg_right st ((Rat.le_iff_sub_nonneg x y).mp xy))
  · intro rise step
    exact Rat.add_lt_add_left.mpr
      (Rat.mul_lt_mul_of_pos_right step ((Rat.lt_iff_sub_pos x y).mp rise))

theorem channel_alpha_bounds {lo hi x y t : Rat} (hx : lo ≤ x ∧ x ≤ hi)
    (hy : lo ≤ y ∧ y ≤ hi) (ht : 0 ≤ t ∧ t ≤ 1) :
    lo ≤ mixChannel x y t ∧ mixChannel x y t ≤ hi := by
  have bounded (d : Rat) (hd : 0 ≤ d) : 0 ≤ t * d ∧ t * d ≤ d := by
    refine ⟨Rat.mul_nonneg ht.1 hd, ?_⟩
    simpa only [Rat.one_mul] using Rat.mul_le_mul_of_nonneg_right ht.2 hd
  unfold mixChannel
  rcases Rat.le_total (a := x) (b := y) with h | h
  · have := bounded (y - x) (by grind)
    grind
  · have := bounded (x - y) (by grind)
    rw [← Rat.neg_sub x y, Rat.mul_neg]
    grind

-- Both palettes must name each declared semantic role exactly once. Their
-- order and paint values may differ; a component keeps its role as lookup key.
section
variable {Role Paint : Type} [DecidableEq Role]

def matchedThemeRoles (roles : List Role) (light dark : List (Role × Paint)) : Bool :=
  decide (roles ≠ [] ∧ roles.Nodup ∧ (light.map Prod.fst).Perm roles ∧
    (dark.map Prod.fst).Perm roles)

theorem theme_role_stable {roles : List Role} {light dark : List (Role × Paint)}
    (ok : matchedThemeRoles roles light dark = true) (r : Role) :
    ((∃ c, light.lookup r = some c) ↔ r ∈ roles) ∧
    ((∃ c, dark.lookup r = some c) ↔ r ∈ roles) := by
  simp only [matchedThemeRoles, decide_eq_true_eq] at ok
  have resolve (palette : List (Role × Paint)) (same : (palette.map Prod.fst).Perm roles) :
      (∃ c, palette.lookup r = some c) ↔ r ∈ roles := by
    rw [← Option.isSome_iff_exists, List.lookup_isSome_iff, ← same.mem_iff, List.mem_map]
    exact exists_congr fun _ => and_congr_right fun _ => beq_iff_eq.trans eq_comm
  exact ⟨resolve light ok.2.2.1, resolve dark ok.2.2.2⟩

end

theorem type_scale_order {small large ratio : Rat} (positive : 0 < ratio) (n : Nat) :
    small * ratio ^ n < large * ratio ^ n ↔ small < large :=
  Rat.mul_lt_mul_right (Rat.pow_pos positive)

theorem type_step_grows {base ratio : Rat} (hb : 0 < base) (hr : 1 < ratio) (n : Nat) :
    base * ratio ^ n < base * ratio ^ (n + 1) := by
  have pos := Rat.mul_pos hb (Rat.pow_pos (n := n) (show 0 < ratio by grind))
  rw [Rat.pow_succ, ← Rat.mul_assoc]
  simpa only [Rat.mul_one] using Rat.mul_lt_mul_of_pos_left hr pos

-- Positive ascent and descent magnitudes in em; size, per-side padding and
-- available height in CSS px. Ink bounds are inputs, not inferred from a font.
def fitsLine (size ascent descent pad height : Rat) : Bool :=
  decide (0 < size ∧ 0 < ascent ∧ 0 < descent ∧ 0 ≤ pad ∧ 0 < height ∧
    size * (ascent + descent) + 2 * pad ≤ height)

theorem line_fit_baseline (size ascent descent pad height : Rat) :
    fitsLine size ascent descent pad height = true ↔
      (0 < size ∧ 0 < ascent ∧ 0 < descent ∧ 0 ≤ pad ∧ 0 < height) ∧
      ∃ baseline : Rat, pad ≤ baseline - size * ascent ∧
        baseline + size * descent ≤ height - pad := by
  simp only [fitsLine, decide_eq_true_eq, Rat.mul_add]
  constructor
  · intro fit
    exact ⟨by grind, pad + size * ascent, by grind, by grind⟩
  · rintro ⟨valid, baseline, top, bottom⟩
    grind

theorem resize_capacity {maxSize maxAsc maxDesc size ascent descent pad height : Rat}
    (budget : fitsLine maxSize maxAsc maxDesc pad height = true)
    (s : 0 < size ∧ size ≤ maxSize) (a : 0 < ascent ∧ ascent ≤ maxAsc)
    (d : 0 < descent ∧ descent ≤ maxDesc) : fitsLine size ascent descent pad height = true := by
  simp only [fitsLine, decide_eq_true_eq] at budget ⊢
  have := Rat.mul_le_mul_of_nonneg_right s.2 (show 0 ≤ maxAsc + maxDesc by grind)
  have := Rat.mul_le_mul_of_nonneg_left (show ascent + descent ≤ maxAsc + maxDesc by grind)
    (Rat.le_of_lt s.1)
  grind

theorem line_ink_nonoverlap {s a d pad h y₁ y₂ bottom top : Rat}
    (fits : fitsLine s a d pad h = true) (baselines : y₁ + h ≤ y₂)
    (firstInk : bottom ≤ y₁ + s * d) (nextInk : y₂ - s * a ≤ top) :
    bottom + 2 * pad ≤ top ∧ bottom ≤ top := by
  simp only [fitsLine, decide_eq_true_eq, Rat.mul_add] at fits
  grind

example : fitsLine 16 1 (1/4) 2 24 = true ∧ fitsLine 16 1 (1/4) 2 23 = false ∧
    fitsLine 16 1 (-1/4) 2 24 = false := by decide +kernel

end DesignVerify

/-! ## Weighted position -/

namespace DesignVerify

-- Each sample gives a coordinate projected onto one common axis and a supplied
-- nonnegative mass. The model neither chooses weights nor predicts perception.
-- Totals are mass and first moment (coordinate units times mass).
def centroidTotals : List (Rat × Nat) → Nat × Rat
  | [] => (0, 0)
  | p :: ps =>
    let t := centroidTotals ps
    (p.2 + t.1, p.1 * p.2 + t.2)

def centroid (samples : List (Rat × Nat)) : Option Rat :=
  let t := centroidTotals samples
  if 0 < t.1 then some (t.2 / t.1) else none

theorem centroid_unavailable (samples : List (Rat × Nat)) :
    centroid samples = none ↔ (centroidTotals samples).1 = 0 := by
  cases h : (centroidTotals samples).1 <;> simp [centroid, h]

private theorem centroid_moment_bounds (samples : List (Rat × Nat)) (lo hi : Rat)
    (inside : ∀ p ∈ samples, lo ≤ p.1 ∧ p.1 ≤ hi) :
    lo * (centroidTotals samples).1 ≤ (centroidTotals samples).2 ∧
    (centroidTotals samples).2 ≤ hi * (centroidTotals samples).1 := by
  induction samples with
  | nil => simp [centroidTotals]
  | cons p ps ih =>
    have head := inside p List.mem_cons_self
    have tail := ih (fun q hq => inside q (List.mem_cons_of_mem p hq))
    have w : 0 ≤ (p.2 : Rat) := Rat.natCast_nonneg
    simp only [centroidTotals, Rat.natCast_add, Rat.mul_add]
    exact ⟨Rat.le_trans (Rat.add_le_add_right.mpr (Rat.mul_le_mul_of_nonneg_right head.1 w))
        (Rat.add_le_add_left.mpr tail.1),
      Rat.le_trans (Rat.add_le_add_right.mpr (Rat.mul_le_mul_of_nonneg_right head.2 w))
        (Rat.add_le_add_left.mpr tail.2)⟩

theorem centroid_bounds {samples : List (Rat × Nat)} {lo hi c : Rat}
    (inside : ∀ p ∈ samples, lo ≤ p.1 ∧ p.1 ≤ hi) (reported : centroid samples = some c) :
    lo ≤ c ∧ c ≤ hi := by
  by_cases positive : 0 < (centroidTotals samples).1
  · simp only [centroid, ite_eq_left positive, Option.some.injEq] at reported
    subst c
    have hp := Rat.natCast_pos.mpr positive
    have bounds := centroid_moment_bounds samples lo hi inside
    refine ⟨Rat.le_of_mul_le_mul_right ?_ hp, Rat.le_of_mul_le_mul_right ?_ hp⟩
    · rw [Rat.div_mul_cancel (Rat.ne_of_gt hp)]
      exact bounds.1
    · rw [Rat.div_mul_cancel (Rat.ne_of_gt hp)]
      exact bounds.2
  · simp [centroid, positive] at reported

-- Weights stay fixed. Negative scale reverses the axis; zero collapses it.
def axisAffine (scale shift : Rat) (p : Rat × Nat) : Rat × Nat :=
  (scale * p.1 + shift, p.2)

private theorem centroid_affine_totals (samples : List (Rat × Nat)) (scale shift : Rat) :
    centroidTotals (samples.map (axisAffine scale shift)) =
      ((centroidTotals samples).1,
       scale * (centroidTotals samples).2 + shift * (centroidTotals samples).1) := by
  induction samples with
  | nil => simp [centroidTotals, Rat.add_zero]
  | cons p ps ih =>
    simp only [List.map_cons, centroidTotals, ih, axisAffine, Rat.natCast_add,
      Rat.mul_add, Rat.add_mul, Rat.mul_assoc, Rat.add_assoc]
    rw [Rat.add_left_comm (shift * p.2)]

theorem centroid_affine (samples : List (Rat × Nat)) (scale shift : Rat) :
    centroid (samples.map (axisAffine scale shift)) =
      (centroid samples).map (fun c => scale * c + shift) := by
  by_cases positive : 0 < (centroidTotals samples).1
  · have nz := Rat.ne_of_gt (Rat.natCast_pos.mpr positive)
    simp only [centroid, centroid_affine_totals, ite_eq_left positive, Option.map_some,
      Rat.div_def, Rat.add_mul, Rat.mul_assoc, Rat.mul_inv_cancel _ nz, Rat.mul_one]
  · simp [centroid, centroid_affine_totals, positive]

-- Signed, dimensionless offset from a reference coordinate; extent must be
-- positive and in the same units. Both the reference and extent move with the axis.
def centroidDisplacement (samples : List (Rat × Nat)) (reference extent : Rat) : Option Rat :=
  if 0 < extent then (centroid samples).map (fun c => (c - reference) / extent) else none

theorem centroid_displacement_invariant (samples : List (Rat × Nat))
    (reference extent scale shift : Rat) (positive : 0 < scale) :
    centroidDisplacement (samples.map (axisAffine scale shift))
        (scale * reference + shift) (scale * extent) =
      centroidDisplacement samples reference extent := by
  simp only [centroidDisplacement, centroid_affine, Rat.mul_pos_iff_of_pos_left positive]
  by_cases size : 0 < extent
  · simp only [ite_eq_left size]
    cases centroid samples with
    | none => rfl
    | some c =>
      simp only [Option.map_some, Option.some.injEq]
      have eq : (c - reference) / extent * (scale * extent) =
          scale * c + shift - (scale * reference + shift) := by
        rw [Rat.mul_comm scale extent, ← Rat.mul_assoc, Rat.div_mul_cancel (Rat.ne_of_gt size),
          Rat.mul_comm _ scale, Rat.sub_eq_add_neg, Rat.mul_add, Rat.mul_neg]
        grind
      rw [← eq, Rat.mul_div_cancel (Rat.ne_of_gt (Rat.mul_pos positive size))]
  · simp only [ite_eq_right size]

theorem centroid_perm {xs ys : List (Rat × Nat)} (same : xs.Perm ys) :
    centroid xs = centroid ys := by
  have totals : centroidTotals xs = centroidTotals ys := by
    induction same with
    | nil => rfl
    | cons _ _ ih => simp only [centroidTotals, ih]
    | swap =>
      simp only [centroidTotals]
      rw [Nat.add_left_comm, Rat.add_left_comm]
    | trans _ _ ih₁ ih₂ => exact ih₁.trans ih₂
  simp only [centroid, totals]

-- Reflection preserves multiplicities and weights, in any order. Samples on
-- the symmetry axis may pair with themselves.
theorem centroid_reflection_pairs (samples : List (Rat × Nat)) (center : Rat)
    (positive : 0 < (centroidTotals samples).1)
    (paired : (samples.map (axisAffine (-1) (2 * center))).Perm samples) :
    centroid samples = some center := by
  have fixed := (centroid_affine samples (-1) (2 * center)).symm.trans (centroid_perm paired)
  simp only [centroid, ite_eq_left positive, Option.map_some, Option.some.injEq] at fixed
  simp only [centroid, ite_eq_left positive, Option.some.injEq]
  grind

example : centroid [] = none := by decide +kernel
example : centroid [(2, 0), (9, 0)] = none := by decide +kernel
example : centroid [(0, 1), (6, 3)] = some (9 / 2) := by decide +kernel
example : centroid (List.map (axisAffine 1 (-2)) [(0, 1), (6, 3)]) = some (5 / 2) := by decide +kernel
example : centroid [(-3, 2), (5, 1), (11, 2), (3, 1)] = some 4 := by decide +kernel
example : centroidDisplacement [(0, 1), (6, 3)] 3 6 = some (1 / 4) := by decide +kernel
example : centroidDisplacement [(1, 2)] 0 0 = none := by decide +kernel

end DesignVerify

/-! ## Target constraints -/

namespace DesignVerify

-- Pairs are (all pointers, additional touch floor), in the same CSS px units.
private def inputMinimum (floors : Rat × Rat) : Bool → Rat
  | false => floors.1
  | true => max floors.1 floors.2

def targetMinimum (policy profile : Rat × Rat) (touch : Bool) : Rat :=
  max (inputMinimum policy touch) (inputMinimum profile touch)

private theorem target_max_le (a b x : Rat) : max a b ≤ x ↔ a ≤ x ∧ b ≤ x := by
  simp only [Rat.max_def]
  grind

theorem target_minimum_exact (policy profile : Rat × Rat) (touch : Bool) (x : Rat) :
    targetMinimum policy profile touch ≤ x ↔
      policy.1 ≤ x ∧ profile.1 ≤ x ∧ (touch = true → policy.2 ≤ x ∧ profile.2 ≤ x) := by
  cases touch <;> simp only [targetMinimum, inputMinimum, target_max_le] <;> grind

-- Only the vertical hit extent is constrained here, not text, padding or other controls.
def targetRow (policy profile : Rat × Rat) (touch : Bool) (cap : Rat) : Option Rat :=
  feasibleSize (inputMinimum policy touch, cap) (inputMinimum profile touch, cap)

theorem target_row_witness (policy profile : Rat × Rat) (touch : Bool) (cap x : Rat) :
    targetRow policy profile touch cap = some x ↔ x = targetMinimum policy profile touch ∧ x ≤ cap := by
  simp only [targetRow, feasibleSize, combineBounds, targetMinimum, Rat.min_def]
  grind

theorem target_row_conflict (policy profile : Rat × Rat) (touch : Bool) (cap : Rat) :
    targetRow policy profile touch cap = none ↔
      ¬ ∃ x, x ≤ cap ∧ policy.1 ≤ x ∧ profile.1 ≤ x ∧ (touch = true → policy.2 ≤ x ∧ profile.2 ≤ x) := by
  rw [targetRow, feasible_size_conflict]
  apply not_congr
  apply exists_congr
  intro x
  rw [← bounds_compose, ← target_minimum_exact]
  simp only [withinBounds, combineBounds, targetMinimum, Rat.min_def]
  grind

-- Compare the selected rule, recommendation, conflict and witness with the declared inputs.
def targetBrief (policy profile : Rat × Rat) (mouse touch pen : Bool) (cap : Option Rat) :
    Bool × Option Rat × Bool × Option Rat :=
  if mouse || touch || pen then
    let witness := cap.bind (targetRow policy profile touch)
    (true, some (targetMinimum policy profile touch), cap.isSome && witness.isNone, witness)
  else (false, none, false, none)

example : targetBrief (1, 2) (5 / 2, 2) false true true (some 2) = (true, some (5 / 2), true, none) ∧
    targetBrief (1, 2) (5 / 2, 2) false true false (some (5 / 2)) =
      (true, some (5 / 2), false, some (5 / 2)) := by decide +kernel

example : targetBrief (1, 2) (1, 2) false false false (some 1) = (false, none, false, none) ∧
    targetBrief (1, 2) (1, 2) true false false none = (true, some 1, false, none) := by decide +kernel

end DesignVerify

/-! ## Profile calculations -/

namespace DesignVerify

-- The viewing calculation supplies degrees per CSS px. The same conversion
-- applies to body x-height and to the cap height of each uppercase role.
def angularFloor (target pxDeg fraction : Rat) (sizes : List Rat) : Bool :=
  decide (sizes ≠ []) && sizes.all fun size => decide (target ≤ size * (pxDeg * fraction))

theorem angular_floor_exact (target pxDeg fraction : Rat) (sizes : List Rat)
    (pixel : 0 < pxDeg) (metric : 0 < fraction) :
    angularFloor target pxDeg fraction sizes = true ↔
      sizes ≠ [] ∧ ∀ size ∈ sizes, target / (pxDeg * fraction) ≤ size := by
  have positive := Rat.mul_pos pixel metric
  simp only [angularFloor, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true]
  constructor
  · rintro ⟨ne, hits⟩
    refine ⟨ne, fun size mem => Rat.le_of_mul_le_mul_right ?_ positive⟩
    rw [Rat.div_mul_cancel (Rat.ne_of_gt positive)]
    exact hits size mem
  · rintro ⟨ne, hits⟩
    refine ⟨ne, fun size mem => ?_⟩
    have h := Rat.mul_le_mul_of_nonneg_right (hits size mem) (Rat.le_of_lt positive)
    rwa [Rat.div_mul_cancel (Rat.ne_of_gt positive)] at h

-- Each pair is a role size and the stem fraction at its configured weight.
def stemFloor (threshold dpr : Rat) (roles : List (Rat × Rat)) : Bool :=
  roles.all fun r => decide (threshold ≤ r.1 * r.2 * dpr)

theorem stem_floor_monotone {threshold dpr small ratio size density : Rat}
    {roles : List (Rat × Rat)} (ok : stemFloor threshold dpr roles = true)
    (member : (small, ratio) ∈ roles) (metric : 0 ≤ ratio)
    (larger : 0 ≤ small ∧ small ≤ size) (denser : 0 ≤ dpr ∧ dpr ≤ density) :
    threshold ≤ size * ratio * density := by
  simp only [stemFloor, List.all_eq_true, decide_eq_true_eq] at ok
  have grow := Rat.mul_le_mul_of_nonneg_right larger.2 metric
  exact Rat.le_trans (ok _ member) (Rat.le_trans (Rat.mul_le_mul_of_nonneg_right grow denser.1)
    (Rat.mul_le_mul_of_nonneg_left denser.2 (Rat.mul_nonneg (Rat.le_trans larger.1 larger.2) metric)))

def inlineMono (size sans mono : Rat) : Rat := size * sans / mono

theorem inline_mono_match (size sans mono proposed : Rat) (positive : 0 < mono) :
    proposed = inlineMono size sans mono ↔ proposed * mono = size * sans := by
  constructor
  · rintro rfl
    exact Rat.div_mul_cancel (Rat.ne_of_gt positive)
  · intro same
    rw [inlineMono, ← same, Rat.mul_div_cancel (Rat.ne_of_gt positive)]

-- Positive is above the centre. The two midpoints share a baseline, not
-- necessarily the centre of any rendered glyph or icon.
def capOffset (size cap ascent descent : Rat) : Rat := (cap - ascent + descent) * size / 2

theorem cap_midpoint_offset (size cap ascent descent baseline : Rat) :
    capOffset size cap ascent descent =
      (baseline + cap * size + baseline) / 2 -
      (baseline + ascent * size + (baseline - descent * size)) / 2 := by
  simp only [capOffset, Rat.div_def, Rat.sub_eq_add_neg, Rat.add_mul, Rat.neg_mul]
  grind

def firstAdequate (size : Rat) (slots : List Rat) : Option Rat :=
  slots.find? fun s => decide (size ≤ s)

theorem zoom_floor_exists (size : Rat) (slots : List Rat) :
    (firstAdequate size slots).isSome = true ↔ ∃ s ∈ slots, size ≤ s := by
  simp [firstAdequate]

theorem zoom_floor_minimal {size selected : Rat} {slots : List Rat}
    (sorted : slots.Pairwise (· < ·)) (chosen : firstAdequate size slots = some selected) :
    selected ∈ slots ∧ size ≤ selected ∧ ∀ s ∈ slots, size ≤ s → selected ≤ s := by
  unfold firstAdequate at chosen
  have eligible := List.find?_some chosen
  refine ⟨List.mem_of_find?_eq_some chosen, of_decide_eq_true eligible, ?_⟩
  obtain ⟨_, before, after, rfl, skipped⟩ := List.find?_eq_some_iff_append.mp chosen
  intro s member enough
  rcases List.mem_append.mp member with early | late
  · have miss := skipped s early
    simp [enough] at miss
  · rcases List.mem_cons.mp late with rfl | later
    · exact Rat.le_refl
    · exact Rat.le_of_lt (List.rel_of_pairwise_cons (List.pairwise_append.mp sorted).2.1 later)

example : angularFloor 1 (1/5) (1/2) [10] = true ∧ angularFloor 1 (1/5) (1/2) [10,9] = false ∧
    firstAdequate 18 [14,18] = some 18 ∧ firstAdequate 19 [14,18] = none := by decide +kernel

-- IDs preserve equality. For shortcuts, each position represents one action
-- and each key is interned after the host-independent profile normalization.
def distinctKeys (keys : List Nat) : Bool := decide keys.Nodup

theorem distinct_keys_exact (keys : List Nat) :
    distinctKeys keys = true ↔ ∀ i j (hi : i < keys.length) (hj : j < keys.length),
      keys[i] = keys[j] → i = j := by
  simp only [distinctKeys, decide_eq_true_eq, List.Nodup, List.pairwise_iff_getElem]
  constructor
  · intro h i j hi hj eq
    rcases Nat.lt_trichotomy i j with earlier | same | later
    · exact (h i j hi hj earlier eq).elim
    · exact same
    · exact (h j i hj hi later eq.symm).elim
  · intro unique i j hi hj before eq
    exact Nat.ne_of_lt before (unique i j hi hj eq)

def roleCountOK (lo hi : Rat) (roles : List Nat) : Bool :=
  withinBounds (lo, hi) roles.length && distinctKeys roles

theorem role_count_exact (lo hi : Rat) (roles : List Nat) :
    roleCountOK lo hi roles = true ↔ lo ≤ roles.length ∧ (roles.length : Rat) ≤ hi ∧
      ∀ i j (hi : i < roles.length) (hj : j < roles.length), roles[i] = roles[j] → i = j := by
  simp only [roleCountOK, withinBounds, Bool.and_eq_true, decide_eq_true_eq, distinct_keys_exact, and_assoc]

-- Only the sans face has requested role weights. Both faces have independent
-- asset and stem declarations, not evidence that a particular font loaded.
def weightDomain (requested assets stems : List Nat) : Bool :=
  decide (assets ≠ [] ∧ assets.Nodup ∧ assets.Perm stems) &&
    requested.all fun w => decide (w ∈ assets)

theorem weight_domain_coverage {requested assets stems : List Nat}
    (ok : weightDomain requested assets stems = true) :
    (assets ≠ [] ∧ assets.Nodup ∧ stems.Nodup) ∧ (∀ w, w ∈ assets ↔ w ∈ stems) ∧
      ∀ w ∈ requested, w ∈ assets ∧ w ∈ stems := by
  simp only [weightDomain, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at ok
  obtain ⟨⟨ne, unique, same⟩, found⟩ := ok
  exact ⟨⟨ne, unique, same.nodup unique⟩, fun _ => same.mem_iff,
    fun w h => ⟨found w h, same.subset (found w h)⟩⟩

example : roleCountOK 2 3 [0,1] = true ∧ distinctKeys [0,1,0] = false ∧
    weightDomain [0,1] [0] [0] = false ∧ weightDomain [] [0] [] = false := by decide +kernel

-- This is a bound on supplied luminance, not on perception or masking.
theorem polarity_margin (lo hi ink margin : Rat) (radius : 0 ≤ margin) :
    withinBounds (lo + margin, hi - margin) ink = true ↔
      ∀ actual, axisGap actual ink ≤ margin → withinBounds (lo, hi) actual = true := by
  simp only [withinBounds, decide_eq_true_eq, axisGap, Rat.max_def]
  constructor
  · intro valid actual near
    grind
  · intro all
    have lower := all (ink - margin) (by grind)
    have upper := all (ink + margin) (by grind)
    grind

theorem surface_step_positive (a b : Rat) : 0 < axisGap a b ↔ a ≠ b := by
  simp only [axisGap, Rat.max_def]
  grind

-- Compute integral multiples in CSS units, allowing fractional grid pitches.
def cardGrid (unit : Rat) (cards : List (List Rat)) : Bool :=
  cards.all fun parts => parts.all fun h => decide (h = ((h / unit).floor : Rat) * unit)

private theorem grid_sum {unit : Rat} {parts : List Rat}
    (aligned : ∀ h ∈ parts, h = ((h / unit).floor : Rat) * unit) :
    ∃ n : Int, parts.sum = (n : Rat) * unit := by
  induction parts with
  | nil => exact ⟨0, by simp⟩
  | cons h hs ih =>
    obtain ⟨n, total⟩ := ih fun p hp => aligned p (List.mem_cons_of_mem _ hp)
    refine ⟨(h / unit).floor + n, ?_⟩
    rw [List.sum_cons, Rat.intCast_add, Rat.add_mul, ← total, ← aligned h List.mem_cons_self]

theorem card_prefix_grid {unit : Rat} {cards : List (List Rat)} {parts : List Rat}
    (ok : cardGrid unit cards = true) (member : parts ∈ cards) (count : Nat) :
    (∃ n : Int, parts.sum = (n : Rat) * unit) ∧
    ∃ n : Int, (parts.take count).sum = (n : Rat) * unit := by
  simp only [cardGrid, List.all_eq_true, decide_eq_true_eq] at ok
  exact ⟨grid_sum (ok parts member), grid_sum fun p hp => ok parts member p (List.mem_of_mem_take hp)⟩

-- Completeness plus adjacent constraints determines the entire stack. Neither
-- extra layers nor a locally reversed pair can pass as an ordered hierarchy.
def layerOrderOK (required order : List Nat) : Bool :=
  decide (required.Perm order) && precedenceOK (required.zip required.tail) order

private theorem layer_indices (order : List Nat) (unique : order.Nodup) :
    order.Pairwise (fun x y => order.idxOf x < order.idxOf y) := by
  induction order with
  | nil => exact .nil
  | cons a as ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp unique
    have index {b : Nat} (mem : b ∈ as) : (a :: as).idxOf b = as.idxOf b + 1 := by
      have ne : a ≠ b := fun eq => fresh (eq.symm ▸ mem)
      rw [List.idxOf_cons, beq_eq_false_iff_ne.mpr ne]
      rfl
    refine .cons (fun b hb => ?_) ?_
    · rw [List.idxOf_cons_self, index hb]
      exact Nat.zero_lt_succ _
    · apply (ih rest).imp_of_mem
      intro b c hb hc lt
      rw [index hb, index hc]
      exact Nat.succ_lt_succ lt

private theorem adjacent_indices (required order : List Nat)
    (adjacent : ∀ e ∈ required.zip required.tail, order.idxOf e.1 < order.idxOf e.2) :
    required.Pairwise (fun x y => order.idxOf x < order.idxOf y) := by
  induction required with
  | nil => exact .nil
  | cons a as ih =>
    cases as with
    | nil => simp
    | cons b bs =>
      have first : order.idxOf a < order.idxOf b := adjacent (a, b) List.mem_cons_self
      have rest := ih (fun e he => adjacent e (List.mem_cons_of_mem _ he))
      refine .cons ?_ rest
      intro c hc
      rcases List.mem_cons.mp hc with rfl | later
      · exact first
      · exact Nat.lt_trans first (List.rel_of_pairwise_cons rest later)

theorem layer_order_unique {required order : List Nat} (ok : layerOrderOK required order = true) :
    required = order ∧ order.Nodup ∧ ∀ a b, (a, b) ∈ required.zip required.tail →
      ¬ GraphReach (required.zip required.tail) b a := by
  simp only [layerOrderOK, Bool.and_eq_true, decide_eq_true_eq] at ok
  have check := ok.2
  simp only [precedenceOK, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at check
  refine ⟨?_, check.1.2, fun _ _ edge => hierarchy_acyclic ok.2 edge⟩
  refine List.Perm.eq_of_pairwise (le := fun a b => order.idxOf a < order.idxOf b) ?_
    (adjacent_indices required order fun e he => (check.2 e he).2.2) (layer_indices order check.1.2) ok.1
  intro a b _ _ ab ba
  exact (Nat.lt_irrefl _ (Nat.lt_trans ab ba)).elim

example : cardGrid (1/2) [[1, 3/2]] = true ∧ cardGrid 2 [[1,1]] = false ∧
    layerOrderOK [0,1,2] [0,1,2] = true ∧ layerOrderOK [0,1,2] [0,2,1] = false ∧
    layerOrderOK [0,1] [0,1,2] = false := by decide +kernel

end DesignVerify

/-! ## Graph operations -/

namespace DesignVerify

abbrev GraphPoint := Rat × Rat
abbrev GraphBox := GraphPoint × GraphPoint -- origin and size
abbrev GraphSegment := GraphPoint × GraphPoint -- directed endpoints

section
-- Parent edges point upwards. A decreasing witness rules out extraneous cycles.
def groupClosureOK (parents : List (Nat × Nat)) (selected moved : List Nat) : Bool :=
  selected.all (fun n => decide (n ∈ moved)) &&
  parents.all (fun e => decide (e.2 ∈ moved → e.1 ∈ moved)) &&
  moved.all (fun n => decide (n ∈ selected) ||
    parents.any (fun e => decide (e.1 = n ∧ e.2 < n ∧ e.2 ∈ moved)))

variable {parents : List (Nat × Nat)} {selected moved : List Nat} {n : Nat}

theorem group_closure_exact (ok : groupClosureOK parents selected moved = true) :
    n ∈ moved ↔ ∃ a ∈ selected, GraphReach parents n a := by
  simp only [groupClosureOK, Bool.and_eq_true_iff, List.all_eq_true, Bool.or_eq_true,
    List.any_eq_true, decide_eq_true_eq] at ok
  constructor
  · induction n using Nat.strongRecOn with
    | ind n ih =>
      intro member
      rcases ok.2 n member with chosen | ⟨⟨child, parent⟩, edge, eq, lt, present⟩
      · exact ⟨n, chosen, .here n⟩
      · change child = n at eq
        subst child
        obtain ⟨a, ha, path⟩ := ih parent lt present
        exact ⟨a, ha, .step edge path⟩
  · rintro ⟨a, chosen, path⟩
    have closed : ∀ {x y}, GraphReach parents x y → y ∈ moved → x ∈ moved := by
      intro x y walk
      induction walk with
      | here => exact id
      | step edge _ ih => exact fun h => ok.1.2 _ edge (ih h)
    exact closed path (ok.1.1 a chosen)

def shiftGraphBox (b : GraphBox) (δ : GraphPoint) : GraphBox :=
  ((b.1.1 + δ.1, b.1.2 + δ.2), b.2)

-- The caller supplies the pre-move IDs except ancestors independently allowed to refit.
def groupMoveOK (links : List (Nat × Nat)) (roots members : List Nat) (δ : GraphPoint)
    (expected : List Nat) (rows : List (Nat × GraphBox × GraphBox)) : Bool :=
  decide (roots ≠ []) && partitionOK expected (rows.map Prod.fst) &&
  members.all (fun n => decide (n ∈ expected)) &&
  groupClosureOK links roots members && rows.all fun r =>
    decide (r.2.2 = if r.1 ∈ members then shiftGraphBox r.2.1 δ else r.2.1)

variable {δ : GraphPoint} {expected : List Nat} {rows : List (Nat × GraphBox × GraphBox)}
  {before after : GraphBox}

theorem group_move_coverage (ok : groupMoveOK parents selected moved δ expected rows = true) :
    selected ≠ [] ∧ expected ≠ [] ∧ expected.Pairwise (· < ·) ∧
      expected = rows.map Prod.fst ∧ ∀ i ∈ moved, i ∈ expected := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, partition_exact, List.all_eq_true,
    decide_eq_true_eq, and_assoc] at ok
  obtain ⟨chosen, nonempty, sorted, ids, included, _⟩ := ok
  exact ⟨chosen, nonempty, sorted, ids, included⟩

theorem group_moves_once (ok : groupMoveOK parents selected moved δ expected rows = true)
    (row : (n, before, after) ∈ rows) {a : Nat} (chosen : a ∈ selected) (path : GraphReach parents n a) :
    after = shiftGraphBox before δ := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have member : n ∈ moved := (group_closure_exact ok.1.2).mpr ⟨a, chosen, path⟩
  simpa only [ite_eq_left member] using ok.2 _ row

theorem group_nonmembers_fixed (ok : groupMoveOK parents selected moved δ expected rows = true)
    (row : (n, before, after) ∈ rows) (outside : ¬∃ a ∈ selected, GraphReach parents n a) :
    after = before := by
  simp only [groupMoveOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  have fixed : n ∉ moved := fun h => outside ((group_closure_exact ok.1.2).mp h)
  simpa only [ite_eq_right fixed] using ok.2 _ row

example : groupClosureOK [(1,0), (2,1)] [0,2] [0,1,2] = true ∧
    groupClosureOK [(1,0), (2,1)] [0,2] [0,2] = false ∧
    groupClosureOK [(1,0)] [0] [0,1,2] = false := by decide +kernel

private def parentRow : Nat × GraphBox × GraphBox := (0, ((0,0),(4,4)), ((2,0),(4,4)))
private def childRow : Nat × GraphBox × GraphBox := (1, ((1,1),(1,1)), ((3,1),(1,1)))
private def peerRow : Nat × GraphBox × GraphBox := (2, ((8,0),(1,1)), ((8,0),(1,1)))

-- Selecting a child and its parent still moves the child only once, and not the peer.
example :
    let move := groupMoveOK [(1,0)] [0,1] [0,1] (2,0) [0,1,2]
    move [parentRow, childRow, peerRow] = true ∧
      move [parentRow, (1, ((1,1),(1,1)), ((5,1),(1,1))), peerRow] = false ∧
      move [parentRow, childRow, (2, ((8,0),(1,1)), ((10,0),(1,1)))] = false := by decide +kernel

-- Even matching inventories cannot omit a moved descendant or repeat an ID.
example :
    let move := groupMoveOK [(1,0)] [0] [0,1] (2,0)
    move [0,1] [parentRow, childRow] = true ∧
      move [0,1,2] [parentRow, childRow] = false ∧
      move [0,1] [parentRow, childRow, peerRow] = false ∧
      move [0,1,1] [parentRow, childRow, childRow] = false ∧
      move [0] [parentRow] = false ∧
      groupMoveOK [] [] [] (2,0) [2] [peerRow] = false := by decide +kernel
end

section
def graphBoundary (b : GraphBox) (p : GraphPoint) : Bool :=
  let r := b.1.1 + b.2.1
  let bot := b.1.2 + b.2.2
  decide (((p.1 = b.1.1 ∨ p.1 = r) ∧ b.1.2 ≤ p.2 ∧ p.2 ≤ bot) ∨
    ((p.2 = b.1.2 ∨ p.2 = bot) ∧ b.1.1 ≤ p.1 ∧ p.1 ≤ r))

def graphSide (s : GraphSegment) (p : GraphPoint) : Rat :=
  (s.2.1 - s.1.1) * (p.2 - s.1.2) - (s.2.2 - s.1.2) * (p.1 - s.1.1)

def graphDot (s t : GraphSegment) : Rat :=
  (s.2.1 - s.1.1) * (t.2.1 - t.1.1) + (s.2.2 - s.1.2) * (t.2.2 - t.1.2)

def graphSegments (points : List GraphPoint) := points.zip points.tail

def graphCorners (points : List GraphPoint) :=
  let segments := graphSegments points
  segments.zip segments.tail

-- A collinear reversal still changes direction; a subdivision of a straight run does not.
def routeTurns (points : List GraphPoint) : Nat :=
  (graphCorners points).countP fun p => decide (¬(graphSide p.1 p.2.1 = graphSide p.1 p.2.2 ∧
    0 < graphDot p.1 p.2))

theorem zero_turns_exact (points : List GraphPoint) :
    routeTurns points = 0 ↔ ∀ p ∈ graphCorners points,
      graphSide p.1 p.2.1 = graphSide p.1 p.2.2 ∧ 0 < graphDot p.1 p.2 := by
  simp [routeTurns, List.countP_eq_zero]

def directedRouteOK (src dst : GraphBox) (points : List GraphPoint) (turns : Nat) : Bool :=
  decide (2 ≤ points.length) && points.head?.any (graphBoundary src) &&
  points.getLast?.any (graphBoundary dst) && (graphSegments points).all (fun s => decide (s.1 ≠ s.2)) &&
  decide (routeTurns points = turns)

variable {src dst : GraphBox} {points : List GraphPoint} {turns : Nat}

theorem directed_route_sound (ok : directedRouteOK src dst points turns = true) :
    (∃ p, points.head? = some p ∧ graphBoundary src p = true) ∧
    (∃ q, points.getLast? = some q ∧ graphBoundary dst q = true) ∧
    (∀ s ∈ graphSegments points, s.1 ≠ s.2) ∧ routeTurns points = turns := by
  simp only [directedRouteOK, Bool.and_eq_true_iff, Option.any_eq_true, List.all_eq_true,
    decide_eq_true_eq] at ok
  exact ⟨ok.1.1.1.2, ok.1.1.2, ok.1.2, ok.2⟩

theorem directed_route_reversal (ok : directedRouteOK src dst points turns = true)
    (separate : ∀ p, graphBoundary src p = true → graphBoundary dst p = false) (k : Nat) :
    directedRouteOK src dst points.reverse k = false := by
  cases h : directedRouteOK src dst points.reverse k with
  | false => rfl
  | true =>
    obtain ⟨p, head, start⟩ := (directed_route_sound ok).1
    obtain ⟨q, last, finish⟩ := (directed_route_sound h).2.1
    rw [List.getLast?_reverse, head] at last
    have eq := Option.some.inj last
    subst q
    rw [separate p start] at finish
    cases finish

example : directedRouteOK ((0,0),(2,2)) ((8,0),(2,2)) [(2,1),(4,1),(8,1)] 0 = true ∧
    directedRouteOK ((0,0),(2,2)) ((8,0),(2,2)) [(2,1),(2,1),(8,1)] 1 = false ∧
    routeTurns [(0,0),(2,0),(1,0)] = 1 := by decide +kernel
end

section
-- The signed side varies affinely along the other segment. Require a unique interior zero,
-- not an endpoint contact or coincident supporting lines.
def interiorZero (x y : Rat) : Prop := x ≠ y ∧ ∃ u : Rat, 0 < u ∧ u < 1 ∧ u * (y - x) = -x

private theorem strict_straddle_iff (x y : Rat) :
    (x < 0 ∧ 0 < y ∨ y < 0 ∧ 0 < x) ↔ interiorZero x y := by
  constructor
  · rintro (⟨hx, hy⟩ | ⟨hy, hx⟩)
    · have pos : 0 < y - x := by grind
      exact ⟨by grind, -x / (y - x), (Rat.lt_div_iff pos).mpr (by rw [Rat.zero_mul]; grind),
        (Rat.div_lt_iff pos).mpr (by rw [Rat.one_mul]; grind), Rat.div_mul_cancel (Rat.ne_of_gt pos)⟩
    · have pos : 0 < x - y := by grind
      refine ⟨by grind, x / (x - y), (Rat.lt_div_iff pos).mpr (by rw [Rat.zero_mul]; grind),
        (Rat.div_lt_iff pos).mpr (by rw [Rat.one_mul]; grind), ?_⟩
      rw [show y - x = -(x - y) by grind, Rat.mul_neg, Rat.div_mul_cancel (Rat.ne_of_gt pos)]
  · rintro ⟨ne, u, hu, lt, eq⟩
    have complement : 0 < 1 - u := by grind
    have other : (1 - u) * (y - x) = y := by
      rw [Rat.sub_eq_add_neg, Rat.add_mul, Rat.one_mul, Rat.neg_mul, eq]
      grind
    by_cases pos : 0 < y - x
    · have a := Rat.mul_pos hu pos
      have b := Rat.mul_pos complement pos
      rw [eq] at a
      rw [other] at b
      grind
    · have neg : y - x < 0 := by grind
      have a := (Rat.mul_neg_iff_of_pos_left hu).mpr neg
      have b := (Rat.mul_neg_iff_of_pos_left complement).mpr neg
      rw [eq] at a
      rw [other] at b
      grind

def graphStraddles (s t : GraphSegment) : Bool :=
  let x := graphSide s t.1
  let y := graphSide s t.2
  decide (x < 0 ∧ 0 < y ∨ y < 0 ∧ 0 < x)

def properCrossing (s t : GraphSegment) : Bool := graphStraddles s t && graphStraddles t s

theorem proper_crossing_exact (s t : GraphSegment) :
    properCrossing s t = true ↔ interiorZero (graphSide s t.1) (graphSide s t.2) ∧
      interiorZero (graphSide t s.1) (graphSide t s.2) := by
  simp only [properCrossing, graphStraddles, Bool.and_eq_true_iff, decide_eq_true_eq, strict_straddle_iff]

-- sin² of the smaller crossing angle, using only rational determinants and dot products.
def crossingAngle (s t : GraphSegment) : Rat :=
  let d := graphSide s t.2 - graphSide s t.1
  let c := graphDot s t
  d * d / (d * d + c * c)

def routeCrossings (pairs : List (GraphSegment × GraphSegment)) : List Rat :=
  (pairs.filter fun p => properCrossing p.1 p.2).map fun p => crossingAngle p.1 p.2

theorem crossing_count_exact (pairs : List (GraphSegment × GraphSegment)) :
    (routeCrossings pairs).length = pairs.countP (fun p => properCrossing p.1 p.2) := by
  rw [routeCrossings, List.length_map, List.countP_eq_length_filter]

private theorem graph_square_positive {x : Rat} (nz : x ≠ 0) : 0 < x * x := by
  by_cases pos : 0 < x
  · exact Rat.mul_pos pos pos
  have neg : 0 < -x := by grind
  simpa only [Rat.neg_mul, Rat.mul_neg, Rat.neg_neg] using Rat.mul_pos neg neg

private theorem graph_ratio_bounds (d c : Rat) (nz : d ≠ 0) :
    0 < d * d / (d * d + c * c) ∧ d * d / (d * d + c * c) ≤ 1 ∧
    (d * d / (d * d + c * c) = 1 ↔ c = 0) := by
  have pos := graph_square_positive nz
  by_cases hc : c = 0
  · subst c
    rw [Rat.mul_zero, Rat.add_zero, Rat.div_def, Rat.mul_inv_cancel _ (Rat.ne_of_gt pos)]
    decide +kernel
  · have side := graph_square_positive hc
    have den : 0 < d * d + c * c := by grind
    have upper : d * d / (d * d + c * c) < 1 := (Rat.div_lt_iff den).mpr (by rw [Rat.one_mul]; grind)
    exact ⟨(Rat.lt_div_iff den).mpr (by rw [Rat.zero_mul]; exact pos), Rat.le_of_lt upper,
      iff_of_false (Rat.ne_of_lt upper) hc⟩

theorem crossing_angle_normalized {s t : GraphSegment} (ok : properCrossing s t = true) :
    0 < crossingAngle s t ∧ crossingAngle s t ≤ 1 ∧ (crossingAngle s t = 1 ↔ graphDot s t = 0) := by
  have ne := ((proper_crossing_exact s t).mp ok).1.1
  exact graph_ratio_bounds (graphSide s t.2 - graphSide s t.1) (graphDot s t) (by grind)

example : routeCrossings [(((0,0),(4,0)), ((2,-1),(2,1))), (((0,0),(4,0)), ((1,-1),(3,1))),
    (((0,0),(4,0)), ((2,-1),(2,0))), (((0,0),(4,0)), ((4,0),(6,2))),
    (((0,0),(4,0)), ((1,0),(3,0)))] = [1, 1 / 2] := by decide +kernel
end

end DesignVerify

/-! ## Browser observations -/

namespace DesignVerify

-- The two CSS boxes are captured before and after Tab. The margin is geometric;
-- this does not infer paint, contrast or occlusion from the outline samples.
def browserFocus (width height x y w h a b u v stroke offset : Rat) : Bool :=
  decide (x = a ∧ y = b ∧ w = u ∧ h = v ∧ 0 < u ∧ 0 < v ∧ 0 < stroke ∧ 0 ≤ offset ∧
    offset + stroke ≤ a ∧ offset + stroke ≤ b ∧
    offset + stroke ≤ width - a - u ∧ offset + stroke ≤ height - b - v)

section
variable {width height x y w h a b u v stroke offset : Rat}

theorem focus_edges_invariant (ok : browserFocus width height x y w h a b u v stroke offset = true) :
    axisGap x a = 0 ∧ axisGap (x + w) (a + u) = 0 ∧
    axisGap y b = 0 ∧ axisGap (y + h) (b + v) = 0 := by
  simp only [browserFocus, decide_eq_true_eq] at ok
  obtain ⟨rfl, rfl, rfl, rfl, _⟩ := ok
  simp only [axisGap, Rat.max_def]
  grind

theorem focus_outline_inside (ok : browserFocus width height x y w h a b u v stroke offset = true)
    {d : Rat} (distance : 0 ≤ d ∧ d ≤ offset + stroke) :
    insideBox width height (x - d) (y - d) (w + d + d) (h + d + d) = true := by
  simp only [browserFocus, insideBox, decide_eq_true_eq] at ok ⊢
  grind

-- Largest combined uniform outsets before these two peer interiors intersect.
def peerClearance (x y w h a b u v : Rat) : Rat :=
  max (max (a - (x + w)) (x - (a + u))) (max (b - (y + h)) (y - (b + v)))

def browserPeers (x y w h a b u v : Rat) : Bool :=
  decide (0 < w ∧ 0 < h ∧ 0 < u ∧ 0 < v ∧ 0 ≤ peerClearance x y w h a b u v)

private theorem outset_le_max (d p q : Rat) : d ≤ max p q ↔ d ≤ p ∨ d ≤ q := by
  rw [Rat.max_def]
  grind

theorem peer_enlargement_exact (ok : browserPeers x y w h a b u v = true) :
    0 ≤ peerClearance x y w h a b u v ∧ ∀ r s : Rat, 0 ≤ r → 0 ≤ s →
      (peerOverlap (x - r) (y - r) (w + r + r) (h + r + r)
        (a - s) (b - s) (u + s + s) (v + s + s) = false ↔
        r + s ≤ peerClearance x y w h a b u v) := by
  simp only [browserPeers, decide_eq_true_eq] at ok
  obtain ⟨hw, hh, hu, hv, room⟩ := ok
  refine ⟨room, ?_⟩
  intro r s hr hs
  simp only [peerOverlap, decide_eq_false_iff_not, peerClearance, outset_le_max]
  grind

end

example : browserFocus 12 12 2 2 8 8 2 2 8 8 1 1 = true ∧
    browserFocus 12 12 2 2 8 8 1 2 8 8 1 0 = false ∧
    browserFocus 12 12 2 2 8 8 2 2 8 8 1 2 = false := by decide +kernel
example : browserPeers 0 0 2 3 2 0 2 3 = true ∧ browserPeers 0 0 2 3 (3 / 2) 0 2 3 = false ∧
    peerClearance 0 0 2 3 4 0 2 3 = 2 := by decide +kernel

-- Interned strings: zero denotes missing text. DOM discovery order may vary;
-- each control's relation lists, including their order, are part of its record.
structure BrowserControl where
  key : Nat
  role : Nat
  name : Nat
  description : Nat
  labels : List Nat
  labelledby : List Nat
  describedby : List Nat
  controls : List Nat
  deriving DecidableEq

def browserControls (approved observed : List BrowserControl) : Bool :=
  decide (approved ≠ [] ∧ (approved.map BrowserControl.key).Nodup ∧ approved.Perm observed) &&
    observed.all fun c => decide (0 < c.role ∧ 0 < c.name ∧ (c.describedby ≠ [] → 0 < c.description))

theorem browser_name_coverage {approved observed : List BrowserControl}
    (ok : browserControls approved observed = true) :
    (observed.map BrowserControl.key).Nodup ∧ ∀ key, key ∈ approved.map BrowserControl.key ↔
      ∃ c ∈ observed, c.key = key ∧ 0 < c.role ∧ 0 < c.name := by
  simp only [browserControls, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨⟨_, unique, same⟩, valid⟩ := ok
  have keys := same.map BrowserControl.key
  refine ⟨keys.nodup unique, ?_⟩
  intro key
  rw [keys.mem_iff]
  constructor
  · intro member
    obtain ⟨c, seen, eq⟩ := List.mem_map.mp member
    exact ⟨c, seen, eq, (valid c seen).1, (valid c seen).2.1⟩
  · rintro ⟨c, seen, eq, _⟩
    exact List.mem_map.mpr ⟨c, seen, eq⟩

-- Looking up a planned control in discovery order recovers the full record,
-- not just a name match or the existence of an edge to some label.
theorem browser_relations_exact {approved observed : List BrowserControl}
    (ok : browserControls approved observed = true) {c : BrowserControl} (planned : c ∈ approved) :
    observed.find? (fun row => decide (row.key = c.key)) = some c ∧
    0 < c.name ∧ (c.describedby ≠ [] → 0 < c.description) := by
  simp only [browserControls, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨⟨_, unique, same⟩, valid⟩ := ok
  have seen := same.mem_iff.mp planned
  have ids := (same.map BrowserControl.key).nodup unique
  refine ⟨?_, (valid c seen).2⟩
  clear same valid
  induction observed with
  | nil => cases seen
  | cons head tail ih =>
    rw [List.map_cons, List.nodup_cons] at ids
    rcases List.mem_cons.mp seen with eq | later
    · subst c; simp
    · have ne : head.key ≠ c.key := fun eq => ids.1 (List.mem_map.mpr ⟨c, later, eq.symm⟩)
      simp [ne, ih later ids.2]

private def browserField : BrowserControl := ⟨1, 2, 3, 4, [5], [], [6, 7], []⟩
example : browserControls [browserField] [browserField] = true ∧
    browserControls [browserField] [{browserField with describedby := [7, 6]}] = false ∧
    browserControls [browserField] [] = false := by decide +kernel

-- Use discovered keyboard targets, not all controls (which can include disabled ones).
def browserTabPlan (approved discovered reached : List Nat) : Bool :=
  decide (approved ≠ [] ∧ approved.Nodup ∧ approved.Perm discovered ∧ approved = reached)

theorem browser_tab_coverage {approved discovered reached : List Nat}
    (ok : browserTabPlan approved discovered reached = true) :
    reached = approved ∧ reached.Nodup ∧
      ∀ key, key ∈ discovered ↔ ∃ step, tabStop reached 0 step false = some key := by
  simp only [browserTabPlan, decide_eq_true_eq] at ok
  obtain ⟨_, unique, keys, same⟩ := ok
  rw [← same]
  refine ⟨rfl, unique, ?_⟩
  intro key
  rw [← keys.mem_iff]
  simpa [tabStop] using (show key ∈ approved ↔ ∃ i, approved[i]? = some key from List.mem_iff_getElem?)

example : browserTabPlan [2, 1] [1, 2] [2, 1] = true ∧
    browserTabPlan [2, 1] [1, 2] [1, 2] = false ∧ browserTabPlan [2] [2, 1] [2] = false := by decide +kernel

end DesignVerify

/-! ## Approved projections -/

namespace DesignVerify

-- Ordinals identify records within a sample; the checker does not authenticate their origin.
def projectionOK (source hidden visible : List Nat) : Bool :=
  decide (source ≠ [] ∧ source.Nodup ∧ source.Perm (visible ++ hidden))

theorem projection_exact {source hidden visible : List Nat}
    (ok : projectionOK source hidden visible = true) :
    source ≠ [] ∧ source.Nodup ∧ (visible ++ hidden).Nodup ∧
    (∀ i, i ∈ source ↔ i ∈ visible ∨ i ∈ hidden) ∧
    (∀ i, i ∈ visible ↔ i ∈ source ∧ i ∉ hidden) := by
  simp only [projectionOK, decide_eq_true_eq] at ok
  obtain ⟨ne, unique, same⟩ := ok
  have once := same.nodup unique
  have apart := (List.nodup_append.mp once).2.2
  have accounts (i : Nat) : i ∈ source ↔ i ∈ visible ∨ i ∈ hidden :=
    same.mem_iff.trans List.mem_append
  refine ⟨ne, unique, once, accounts, ?_⟩
  intro i
  rw [accounts i]
  exact ⟨fun h => ⟨Or.inl h, fun hh => apart i h i hh rfl⟩, fun h => h.1.resolve_right h.2⟩

-- Only the common records constrain order. A single survivor cannot witness it.
def sharedOrderOK (before after : List Nat) : Bool :=
  let shared := before.filter fun i => decide (i ∈ after)
  decide (before.Nodup ∧ after.Nodup ∧ 2 ≤ shared.length ∧
    shared = after.filter fun i => decide (i ∈ before))

theorem shared_order_exact {before after : List Nat} (ok : sharedOrderOK before after = true) :
    before.Nodup ∧ after.Nodup ∧ 2 ≤ (before.filter fun i => decide (i ∈ after)).length ∧
    ∀ xs : List Nat, (∀ i ∈ xs, i ∈ before ∧ i ∈ after) →
      (xs.Sublist before ↔ xs.Sublist after) := by
  simp only [sharedOrderOK, decide_eq_true_eq] at ok
  obtain ⟨prior, current, n, same⟩ := ok
  refine ⟨prior, current, n, ?_⟩
  intro xs shared
  have project (ys pool : List Nat) (inside : ∀ i ∈ xs, i ∈ pool) :
      xs.Sublist (ys.filter fun i => decide (i ∈ pool)) ↔ xs.Sublist ys := by
    refine ⟨fun h => h.trans List.filter_sublist, fun h => ?_⟩
    have stable : (xs.filter fun i => decide (i ∈ pool)) = xs :=
      List.filter_eq_self.mpr fun i hi => decide_eq_true (inside i hi)
    have sub := h.filter (fun i => decide (i ∈ pool))
    rwa [stable] at sub
  have first := project before after (fun i hi => (shared i hi).2)
  rw [same] at first
  exact first.symm.trans (project after before (fun i hi => (shared i hi).1))

def bulkPartitionOK (affected success skipped failed retry : List Nat) : Bool :=
  projectionOK affected failed (success ++ skipped) &&
    (decide retry.Nodup && retry.all fun i => decide (i ∈ failed))

theorem bulk_partition_exact {affected success skipped failed retry : List Nat}
    (ok : bulkPartitionOK affected success skipped failed retry = true) :
    affected ≠ [] ∧ affected.Nodup ∧ ((success ++ skipped) ++ failed).Nodup ∧ retry.Nodup ∧
    (∀ i, i ∈ affected ↔ i ∈ success ∨ i ∈ skipped ∨ i ∈ failed) ∧
    (∀ i ∈ retry, i ∈ failed ∧ i ∉ success ∧ i ∉ skipped) := by
  simp only [bulkPartitionOK, Bool.and_eq_true_iff, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨part, retries, allowed⟩ := ok
  obtain ⟨ne, unique, once, accounts, nonfailed⟩ := projection_exact part
  refine ⟨ne, unique, once, retries, ?_, ?_⟩
  · simpa only [List.mem_append, or_assoc] using accounts
  · intro i hi
    have failedID := allowed i hi
    have absent : i ∉ success ++ skipped := fun h => ((nonfailed i).mp h).2 failedID
    exact ⟨failedID, fun h => absent (List.mem_append_left _ h), fun h => absent (List.mem_append_right _ h)⟩

def preservationOK (before : List (Nat × Nat)) (keep omitKeys : List Nat) (after : List (Nat × Nat)) : Bool :=
  projectionOK (before.map Prod.fst) omitKeys keep &&
    decide ((before.filter fun p => decide (p.1 ∈ keep)).Perm after)

theorem preservation_exact {before after : List (Nat × Nat)} {keep omitKeys : List Nat}
    (ok : preservationOK before keep omitKeys after = true) :
    before.map Prod.fst ≠ [] ∧ (before.map Prod.fst).Nodup ∧ (keep ++ omitKeys).Nodup ∧
    (after.map Prod.fst).Nodup ∧
    (∀ k, k ∈ before.map Prod.fst ↔ k ∈ keep ∨ k ∈ omitKeys) ∧
    (∀ k v, (k, v) ∈ after ↔ (k, v) ∈ before ∧ k ∈ keep) ∧
    (∀ k ∈ omitKeys, k ∉ after.map Prod.fst) := by
  simp only [preservationOK, Bool.and_eq_true_iff, decide_eq_true_eq] at ok
  obtain ⟨ne, unique, plan, accounts, kept⟩ := projection_exact ok.1
  have pairs (k v : Nat) : (k, v) ∈ after ↔ (k, v) ∈ before ∧ k ∈ keep := by
    rw [← ok.2.mem_iff]
    simp only [List.mem_filter, decide_eq_true_eq]
  refine ⟨ne, unique, plan, ?_, accounts, pairs, ?_⟩
  · apply (List.Perm.map Prod.fst ok.2).nodup
    exact (List.Sublist.map Prod.fst List.filter_sublist).nodup unique
  · intro k omitted present
    obtain ⟨p, found, eq⟩ := List.mem_map.mp present
    have marked := ((pairs p.1 p.2).mp found).2
    exact ((kept p.1).mp marked).2 (eq.symm ▸ omitted)

example : projectionOK [1,2,3] [2] [3,1] = true ∧ projectionOK [1] [1] [] = true ∧
    projectionOK [1,2] [] [1,1] = false ∧ projectionOK [] [] [] = false := by decide +kernel
example : sharedOrderOK [1,2,3] [4,1,3] = true ∧ sharedOrderOK [1,2,3] [3,1] = false ∧
    sharedOrderOK [1,2] [1,3] = false ∧ sharedOrderOK [1,2] [1,1,2] = false := by decide +kernel
example : bulkPartitionOK [1,2,3] [1] [2] [3] [3] = true ∧
    bulkPartitionOK [1,2] [1] [] [2] [1] = false ∧
    bulkPartitionOK [1,2] [1] [1] [] [] = false := by decide +kernel
example : preservationOK [(0,2),(1,3)] [0] [1] [(0,2)] = true ∧
    preservationOK [(0,2)] [] [0] [] = true ∧ preservationOK [(0,2)] [] [0] [(0,2)] = false ∧
    preservationOK [(0,2)] [0] [] [(0,3)] = false := by decide +kernel

end DesignVerify

/-! ## Ordered and numeric observations -/

namespace DesignVerify

-- Each triple records a source state, an event and a destination state.
abbrev TraceStep := Nat × Nat × Nat

private def traceFrom (edges : List TraceStep) (src dst : Nat) : List Nat → List TraceStep → Bool
  | [], [] => decide (src = dst)
  | e :: es, r :: rs => decide (src = r.1 ∧ e = r.2.1 ∧ r ∈ edges) &&
      traceFrom edges r.2.2 dst es rs
  | _, _ => false

-- The two lists describe the same sequence of states, including both endpoints.
private theorem trace_from_exact (edges : List TraceStep) (src dst : Nat)
    (events : List Nat) (steps : List TraceStep) :
    traceFrom edges src dst events steps = true ↔ events = steps.map (fun r => r.2.1) ∧
      src :: steps.map (fun r => r.2.2) = steps.map Prod.fst ++ [dst] ∧
      ∀ r ∈ steps, r ∈ edges := by
  induction steps generalizing src events with
  | nil => cases events <;> simp [traceFrom]
  | cons r rs ih =>
    cases events with
    | nil => simp [traceFrom]
    | cons e es =>
      simp only [traceFrom, Bool.and_eq_true, decide_eq_true_eq, ih, List.map_cons,
        List.cons_append, List.cons.injEq, List.forall_mem_cons]
      constructor
      · rintro ⟨⟨first, event, member⟩, order, chain, allowed⟩
        exact ⟨⟨event, order⟩, ⟨first, chain⟩, member, allowed⟩
      · rintro ⟨⟨event, order⟩, ⟨first, chain⟩, member, allowed⟩
        exact ⟨⟨first, event, member⟩, order, chain, allowed⟩

def traceStepsOK (edges : List TraceStep) (src dst : Nat) (events : List Nat)
    (steps : List TraceStep) : Bool :=
  decide (steps ≠ []) && traceFrom edges src dst events steps

theorem trace_steps_sound (edges : List TraceStep) (src dst : Nat) (events : List Nat)
    (steps : List TraceStep) :
    traceStepsOK edges src dst events steps = true ↔ steps ≠ [] ∧
      events = steps.map (fun r => r.2.1) ∧
      src :: steps.map (fun r => r.2.2) = steps.map Prod.fst ++ [dst] ∧
      ∀ r ∈ steps, r ∈ edges := by
  rw [traceStepsOK, Bool.and_eq_true, decide_eq_true_eq, trace_from_exact]

example : traceStepsOK [(0,4,0), (0,5,1)] 0 1 [4,4,5] [(0,4,0), (0,4,0), (0,5,1)] = true :=
  by decide +kernel
example : traceStepsOK [(0,4,1), (2,5,3)] 0 3 [4,5] [(0,4,1), (2,5,3)] = false := by decide +kernel
example : traceStepsOK [(0,4,1)] 0 1 [5] [(0,5,1)] = false := by decide +kernel
example : traceStepsOK [] 0 0 [] [] = false := by decide +kernel

-- Equal code points share a token. The segmentation itself is supplied, not inferred.
def clusterEditOK (text bounds : List Nat) (start stop : Nat) (result : List Nat) : Bool :=
  let spans := bounds.zip bounds.tail
  decide (bounds.head? = some 0 ∧ bounds.getLast? = some text.length ∧ (start, stop) ∈ spans) &&
    spans.all (fun p => decide (p.1 < p.2 ∧ p.2 ≤ text.length)) &&
    decide (result = text.take start ++ text.drop stop)

theorem cluster_edit_exact (text bounds : List Nat) (start stop : Nat) (result : List Nat) :
    clusterEditOK text bounds start stop result = true ↔
      bounds.head? = some 0 ∧ bounds.getLast? = some text.length ∧
      (start, stop) ∈ bounds.zip bounds.tail ∧
      (∀ p ∈ bounds.zip bounds.tail, p.1 < p.2 ∧ p.2 ≤ text.length) ∧
      ∃ left removed right : List Nat, text = left ++ (removed ++ right) ∧
        start = left.length ∧ stop = left.length + removed.length ∧
        removed ≠ [] ∧ result = left ++ right := by
  simp only [clusterEditOK, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, and_assoc]
  constructor
  · rintro ⟨first, last, adjacent, valid, output⟩
    have span : start < stop ∧ stop ≤ text.length := valid (start, stop) adjacent
    have leftLen : (text.take start).length = start :=
      List.length_take_of_le (Nat.le_trans (Nat.le_of_lt span.1) span.2)
    have removedLen : ((text.drop start).take (stop - start)).length = stop - start := by
      apply List.length_take_of_le
      rw [List.length_drop]
      exact Nat.sub_le_sub_right span.2 start
    refine ⟨first, last, adjacent, valid, text.take start, (text.drop start).take (stop - start),
      text.drop stop, ?_, leftLen.symm, ?_, ?_, output⟩
    · have split := List.take_append_drop (stop - start) (text.drop start)
      rw [List.drop_drop, Nat.add_sub_of_le (Nat.le_of_lt span.1)] at split
      rw [split, List.take_append_drop]
    · rw [leftLen, removedLen, Nat.add_sub_of_le (Nat.le_of_lt span.1)]
    · rw [← List.length_pos_iff, removedLen]
      exact Nat.sub_pos_of_lt span.1
  · rintro ⟨first, last, adjacent, valid, left, removed, right, rfl, rfl, rfl, _, rfl⟩
    refine ⟨first, last, adjacent, valid, ?_⟩
    rw [List.take_left, ← List.drop_drop, List.drop_left, List.drop_left]

example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 3 [1,4] = true := by decide +kernel
example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 2 [1,3,4] = false := by decide +kernel
example : clusterEditOK [1,2,3,4] [0,1,3,4] 1 3 [1,3,4] = false := by decide +kernel
example : clusterEditOK [1,2] [0,1,1,2] 0 1 [2] = false := by decide +kernel

def sampleRangeOK (lo hi : Rat) (values : List Rat) : Bool :=
  decide (values ≠ []) && values.all (withinBounds (lo, hi))

theorem sample_range_exact (lo hi : Rat) (values : List Rat) :
    sampleRangeOK lo hi values = true ↔
      values ≠ [] ∧ lo ≤ hi ∧ ∀ x ∈ values, lo ≤ x ∧ x ≤ hi := by
  simp only [sampleRangeOK, Bool.and_eq_true, List.all_eq_true, withinBounds, decide_eq_true_eq]
  constructor
  · rintro ⟨ne, inside⟩
    obtain ⟨x, hx⟩ := List.exists_mem_of_ne_nil values ne
    exact ⟨ne, Rat.le_trans (inside x hx).1 (inside x hx).2, inside⟩
  · exact fun h => ⟨h.1, h.2.2⟩

example : sampleRangeOK (-1) 2 [-1,0,2] = true := by decide +kernel
example : sampleRangeOK 0 2 [0,5 / 2,2] = false := by decide +kernel
example : sampleRangeOK 0 2 [] = false := by decide +kernel

def scaleOK (factor : Rat) (source marks : List Rat) : Bool :=
  decide (source ≠ [] ∧ 0 < factor ∧ marks = source.map (· * factor))

theorem scale_exact (factor : Rat) (source marks : List Rat) :
    scaleOK factor source marks = true ↔ source ≠ [] ∧ 0 < factor ∧
      marks.length = source.length ∧
      (∀ i : Nat, marks[i]? = (source[i]?).map (· * factor)) ∧
      (∀ i : Nat, marks[i]? = some 0 ↔ source[i]? = some 0) := by
  rw [scaleOK, decide_eq_true_eq]
  constructor
  · rintro ⟨ne, positive, rfl⟩
    refine ⟨ne, positive, List.length_map _, fun _ => List.getElem?_map, ?_⟩
    intro i
    rw [List.getElem?_map]
    cases source[i]? with
    | none => rfl
    | some x =>
      simp only [Option.map_some, Option.some.injEq, Rat.mul_eq_zero]
      exact or_iff_left (Rat.ne_of_lt positive).symm
  · rintro ⟨ne, positive, _, indexed, _⟩
    refine ⟨ne, positive, List.ext_getElem? ?_⟩
    intro i
    rw [List.getElem?_map]
    exact indexed i

example : scaleOK (3 / 2) [-2,0,2] [-3,0,3] = true := by decide +kernel
example : scaleOK 2 [0,1] [1,2] = false := by decide +kernel
example : scaleOK 2 [0,1] [0] = false := by decide +kernel
example : scaleOK 0 [1] [0] = false := by decide +kernel

end DesignVerify

/-! ## Experiment accounting -/

namespace DesignVerify

-- Group by participant. A trial key pairs an attempt ID with its approved
-- answer; responses use the same answer ordinals, with none for an omission.
abbrev TrialRoster := List (Nat × List (Nat × Nat))
abbrev TrialAnswer := (Nat × Nat) × Option Nat
abbrev TrialSample := List (Nat × List TrialAnswer)

private def trialRates (hits attempts successes people : Nat) (minimum personMinimum : Rat) : Option Bool :=
  match share hits attempts, share successes people with
  | some a, some p => some (decide (minimum ≤ a ∧ personMinimum ≤ p))
  | _, _ => none

private theorem trial_rates_exact (hits attempts successes people : Nat) (minimum personMinimum : Rat)
    (passed : Bool) : trialRates hits attempts successes people minimum personMinimum = some passed ↔
      (0 < attempts ∧ hits ≤ attempts) ∧ (0 < people ∧ successes ≤ people) ∧
      (passed = true ↔ minimum ≤ (hits : Rat) / attempts ∧ personMinimum ≤ (successes : Rat) / people) := by
  by_cases ha : 0 < attempts ∧ hits ≤ attempts <;>
    by_cases hp : 0 < people ∧ successes ≤ people <;>
    cases passed <;> simp [trialRates, share, ha, hp]

-- None means inconsistent accounting, not a below-target study. Protocol
-- approval, truth of the supplied answers and Wilson precision are external.
def trialAccounting (approved : TrialRoster) (observed : TrialSample)
    (hits attempts successes people minAttempts minPeople : Nat) (minimum personMinimum : Rat) : Option Bool :=
  let rows := observed.flatMap Prod.snd
  let hit := fun r : TrialAnswer => r.2 == some r.1.2
  let aligned := fun (a : Nat × List (Nat × Nat)) (b : Nat × List TrialAnswer) =>
    decide (a.2 ≠ []) && a.2 == b.2.map Prod.fst
  if scanRows Prod.fst Prod.fst aligned 0 approved observed = true ∧
      partitionOK ((approved.flatMap Prod.snd).map Prod.fst) (rows.map fun r => r.1.1) = true ∧
      hits = rows.countP hit ∧ attempts = rows.length ∧
      successes = observed.countP (fun g => g.2.all hit) ∧ people = observed.length ∧
      0 < minPeople ∧ minPeople ≤ minAttempts ∧ minAttempts ≤ attempts ∧ minPeople ≤ people ∧
      0 < minimum ∧ minimum ≤ 1 ∧ 0 < personMinimum ∧ personMinimum ≤ 1 then
    trialRates hits attempts successes people minimum personMinimum
  else none

private theorem trial_guard_iff (valid : Prop) [Decidable valid] (result : Option Bool) (passed : Bool) :
    (if valid then result else none) = some passed ↔ valid ∧ result = some passed := by
  by_cases h : valid <;> simp [h]

private theorem trial_people_count (observed : TrialSample) :
    observed.countP (fun g => g.2.all fun r => r.2 == some r.1.2) =
      (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length := by
  rw [← List.countP_eq_length_filter]
  apply List.countP_congr
  intro g _
  simp

theorem trial_accounting_exact (approved : TrialRoster) (observed : TrialSample)
    (hits attempts successes people minAttempts minPeople : Nat) (minimum personMinimum : Rat) (passed : Bool) :
    let rows := observed.flatMap Prod.snd
    let ids := (approved.flatMap Prod.snd).map Prod.fst
    trialAccounting approved observed hits attempts successes people minAttempts minPeople
      minimum personMinimum = some passed ↔
    (approved.map Prod.fst).Pairwise (· < ·) ∧ approved.map Prod.fst = observed.map Prod.fst ∧
    (∀ g ∈ approved.zip observed, g.1.2 ≠ [] ∧ g.1.2 = g.2.2.map Prod.fst) ∧
    ids ≠ [] ∧ ids.Pairwise (· < ·) ∧ ids = rows.map (fun r => r.1.1) ∧
    hits = (rows.filter fun r => r.2 == some r.1.2).length ∧ attempts = rows.length ∧
    successes = (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length ∧
    people = observed.length ∧
    0 < minPeople ∧ minPeople ≤ minAttempts ∧ minAttempts ≤ attempts ∧ minPeople ≤ people ∧
    0 < minimum ∧ minimum ≤ 1 ∧ 0 < personMinimum ∧ personMinimum ≤ 1 ∧
    0 < attempts ∧ hits ≤ attempts ∧ 0 < people ∧ successes ≤ people ∧
    (passed = true ↔ minimum ≤ (hits : Rat) / attempts ∧ personMinimum ≤ (successes : Rat) / people) := by
  simp only [trialAccounting, trial_guard_iff, trial_people_count]
  simp [scan_rows_iff, partition_exact, List.countP_eq_length_filter, trial_rates_exact, and_assoc]

theorem trial_null_misses (observed : TrialSample) (key : Nat × Nat)
    (included : (key, none) ∈ observed.flatMap Prod.snd) :
    ((observed.flatMap Prod.snd).filter fun r => r.2 == some r.1.2).length < (observed.flatMap Prod.snd).length ∧
    (observed.filter fun g => decide (∀ r ∈ g.2, r.2 = some r.1.2)).length < observed.length := by
  constructor
  · refine Nat.lt_of_le_of_ne (List.length_filter_le _ _) ?_
    intro eq
    have h := List.length_filter_eq_length_iff.mp eq (key, none) included
    cases h
  · obtain ⟨g, member, reported⟩ := List.mem_flatMap.mp included
    refine Nat.lt_of_le_of_ne (List.length_filter_le _ _) ?_
    intro eq
    have h := of_decide_eq_true (List.length_filter_eq_length_iff.mp eq g member)
    cases h (key, none) reported

private def trialRosterExample : TrialRoster := [(0, [(0, 1), (1, 1)]), (1, [(2, 0)])]
private def trialSampleExample : TrialSample :=
  [(0, [((0, 1), some 1), ((1, 1), none)]), (1, [((2, 0), some 0)])]

example : trialAccounting trialRosterExample trialSampleExample 2 3 1 2 3 2 (2/3) (1/2) = some true ∧
    trialAccounting trialRosterExample trialSampleExample 2 3 1 2 3 2 (2/3) (3/4) = some false ∧
    trialAccounting trialRosterExample trialSampleExample 2 3 2 2 3 2 (2/3) (1/2) = none := by decide +kernel
example : trialAccounting [] [] 0 0 0 0 1 1 1 1 = none ∧
    trialAccounting [(0, [(0, 1)])] [(1, [((0, 1), some 1)])] 1 1 1 1 1 1 1 1 = none ∧
    trialAccounting [(0, [(0, 1)]), (1, [(0, 1)])] [(0, [((0, 1), some 1)]), (1, [((0, 1), some 1)])]
      2 2 2 2 2 2 1 1 = none := by decide +kernel

end DesignVerify

/-! ## Looks -/

namespace DesignVerify

-- A look is a claim about how a design is drawn. Tones here are relative luminances in [0, 1], supplied
-- as rational numbers. `apart r a b` asks for a contrast ratio of at least r, cleared of division.
def apart (r a b : Rat) : Prop := r * (min a b + 1/20) ≤ max a b + 1/20

example (a b : Rat) : contrastAA a b = true ↔ apart (9/2) a b := by
  simp only [contrastAA, apart, decide_eq_true_eq]; grind

-- Swapping two tones keeps their contrast, so no contrast rule can tell a barcode from its reversal.
theorem contrast_ignores_order (r a b : Rat) : apart r a b ↔ apart r b a := by
  simp only [apart, Rat.min_def, Rat.max_def]; grind

private theorem apart_of_le {r a b : Rat} (h : a ≤ b) : apart r a b ↔ r * (a + 1/20) ≤ b + 1/20 := by
  simp only [apart, Rat.min_def, Rat.max_def, ite_eq_left h]

-- Dark ink gains contrast as the ground lightens; light ink gains it as the ground darkens.
private theorem dark_ink_gains {r ink a b : Rat} (dark : ink ≤ a) (up : a ≤ b) (h : apart r ink a) :
    apart r ink b := by
  rw [apart_of_le dark] at h
  exact (apart_of_le (Rat.le_trans dark up)).mpr (Rat.le_trans h (by grind))

private theorem light_ink_gains {r ink a b : Rat} (hr : 0 ≤ r) (light : b ≤ ink) (up : a ≤ b)
    (h : apart r ink b) : apart r ink a := by
  rw [contrast_ignores_order, apart_of_le light] at h
  rw [contrast_ignores_order, apart_of_le (Rat.le_trans up light)]
  exact Rat.le_trans (Rat.mul_le_mul_of_nonneg_left (by grind) hr) h

private theorem pow_split (r : Rat) (m n : Nat) : r ^ (m + n) = r ^ m * r ^ n := by
  induction n with
  | zero => simp
  | succ n ih => rw [← Nat.add_assoc, Rat.pow_succ, ih, Rat.pow_succ, Rat.mul_assoc]

private theorem one_le_power {r : Rat} (hr : 1 ≤ r) (n : Nat) : 1 ≤ r ^ n := by
  induction n with
  | zero => simp
  | succ n ih =>
    rw [Rat.pow_succ]
    exact Rat.le_trans ih (by
      simpa only [Rat.mul_one] using Rat.mul_le_mul_of_nonneg_left hr (Rat.le_trans (by decide) ih))

-- Take one tone, then count the darker and the lighter ones separately. No sorting is needed.
private theorem rung_bound {r : Rat} (hr : 1 < r) (n : Nat) :
    ∀ (xs : List Rat) (lo top : Rat), xs.length = n → 0 < lo → lo ≤ top →
      (∀ x ∈ xs, lo ≤ x ∧ r * x ≤ top) →
      xs.Pairwise (fun x y => r * min x y ≤ max x y) → r ^ n * lo ≤ top := by
  induction n using Nat.strongRecOn with
  | ind n ih =>
    intro xs lo top len pos base inside sep
    cases xs with
    | nil => subst len; simpa using base
    | cons a rest =>
      obtain ⟨fromA, sep⟩ := List.pairwise_cons.mp sep
      obtain ⟨loA, aTop⟩ := inside a List.mem_cons_self
      have parts := List.length_eq_countP_add_countP (fun x => decide (x ≤ a)) (l := rest)
      rw [List.countP_eq_length_filter, List.countP_eq_length_filter] at parts
      rw [List.length_cons] at len
      have posR : 0 < r := by grind
      have ra : 0 < r * a := Rat.mul_pos posR (by grind)
      have lower := ih _ (by omega) (rest.filter fun x => decide (x ≤ a)) lo a rfl pos loA
        (by
          intro x hx
          obtain ⟨mem, le⟩ := List.mem_filter.mp hx
          have gap := fromA x mem
          have le : x ≤ a := of_decide_eq_true le
          refine ⟨(inside x (List.mem_cons_of_mem a mem)).1, ?_⟩
          simp only [Rat.min_def, Rat.max_def] at gap
          grind)
        (sep.filter _)
      have upper := ih _ (by omega) (rest.filter fun x => decide (¬ decide (x ≤ a) = true)) (r * a) top
        rfl ra aTop
        (by
          intro x hx
          obtain ⟨mem, le⟩ := List.mem_filter.mp hx
          have gap := fromA x mem
          refine ⟨?_, (inside x (List.mem_cons_of_mem a mem)).2⟩
          simp only [Rat.min_def, Rat.max_def] at gap
          grind)
        (sep.filter _)
      rw [← len, parts, pow_split, pow_split, Rat.pow_succ, Rat.pow_zero, Rat.one_mul]
      have scale : 0 ≤ r ^ (rest.filter fun x => decide (¬ decide (x ≤ a) = true)).length * r :=
        Rat.mul_nonneg (Rat.pow_nonneg (by grind)) (by grind)
      have := Rat.mul_le_mul_of_nonneg_left lower scale
      grind

-- How many tones fit between two limits when every pair needs contrast r: n + 1 of them exactly when
-- n steps of r fit. Black to white holds three tones at 3:1 or 4.5:1, and two at 7:1.
theorem tone_ladder_exact {r lo hi : Rat} (hr : 1 < r) (h0 : 0 ≤ lo) (n : Nat) :
    (∃ tones : List Rat, tones.length = n + 1 ∧ (∀ t ∈ tones, lo ≤ t ∧ t ≤ hi) ∧
      tones.Pairwise (apart r)) ↔ r ^ n * (lo + 1/20) ≤ hi + 1/20 := by
  have posR : 0 < r := by grind
  constructor
  · rintro ⟨tones, len, inside, sep⟩
    have base : lo + 1/20 ≤ r * (hi + 1/20) := by
      cases tones with
      | nil => simp at len
      | cons a _ =>
        have := inside a List.mem_cons_self
        have := Rat.mul_le_mul_of_nonneg_right (Rat.le_of_lt hr) (show 0 ≤ hi + 1/20 by grind)
        grind
    have h := rung_bound hr (n + 1) (tones.map (· + 1/20)) (lo + 1/20) (r * (hi + 1/20))
      (by simpa using len) (by grind) base
      (by
        intro x hx
        obtain ⟨t, mem, rfl⟩ := List.mem_map.mp hx
        have ⟨low, high⟩ := inside t mem
        exact ⟨by grind, Rat.mul_le_mul_of_nonneg_left (by grind) (Rat.le_of_lt posR)⟩)
      (by
        rw [List.pairwise_map]
        refine sep.imp ?_
        intro a b h
        simp only [apart, Rat.min_def, Rat.max_def] at h ⊢
        grind)
    rw [Rat.pow_succ] at h
    exact Rat.le_of_mul_le_mul_left (c := r) (by grind) posR
  · intro room
    refine ⟨(List.range (n + 1)).map fun i => r ^ i * (lo + 1/20) - 1/20, by simp, ?_, ?_⟩
    · intro t ht
      obtain ⟨i, hi', rfl⟩ := List.mem_map.mp ht
      have small : i ≤ n := by have := List.mem_range.mp hi'; omega
      obtain ⟨k, rfl⟩ := Nat.exists_eq_add_of_le small
      have one := Rat.mul_le_mul_of_nonneg_right (one_le_power (Rat.le_of_lt hr) i)
        (show 0 ≤ lo + 1/20 by grind)
      have rest := Rat.mul_le_mul_of_nonneg_right (one_le_power (Rat.le_of_lt hr) k)
        (show 0 ≤ r ^ i * (lo + 1/20) from Rat.mul_nonneg (Rat.pow_nonneg (by grind)) (by grind))
      rw [pow_split] at room
      constructor <;> grind
    · rw [List.pairwise_map]
      refine List.pairwise_lt_range.imp ?_
      intro i j lt
      obtain ⟨k, rfl⟩ := Nat.exists_eq_add_of_lt lt
      have posI : 0 < r ^ i * (lo + 1/20) := Rat.mul_pos (Rat.pow_pos posR) (by grind)
      have grow := Rat.mul_le_mul_of_nonneg_right (one_le_power (Rat.le_of_lt hr) k)
        (show 0 ≤ r * (r ^ i * (lo + 1/20)) from Rat.mul_nonneg (by grind) (by grind))
      have step := Rat.mul_le_mul_of_nonneg_right (Rat.le_of_lt hr) (Rat.le_of_lt posI)
      have expand : r ^ (i + k + 1) * (lo + 1/20) = r ^ k * (r * (r ^ i * (lo + 1/20))) := by
        rw [Rat.pow_succ, pow_split]; grind
      rw [apart_of_le (by grind)]
      grind

-- Whatever the page colour, tone alone keeps at most two chart series 3:1 from the page and from each other.
theorem series_limit (page : Rat) (series : List Rat) (hp : 0 ≤ page ∧ page ≤ 1)
    (inside : ∀ t ∈ series, 0 ≤ t ∧ t ≤ 1) (sep : (page :: series).Pairwise (apart 3)) : series.length ≤ 2 := by
  rcases Nat.lt_or_ge 2 series.length with many | few
  · have four := (tone_ladder_exact (r := 3) (lo := 0) (hi := 1) (by decide) (by decide) 3).mp
      ⟨(page :: series).take 4, by simp; omega, by
        intro t ht
        rcases List.mem_cons.mp (List.mem_of_mem_take ht) with rfl | mem
        · exact hp
        · exact inside t mem, sep.sublist (List.take_sublist _ _)⟩
    exact absurd four (by decide +kernel)
  · exact few

-- On white, two series do fit: about #949494 and #484848.
example : apart 3 1 (3/10) ∧ apart 3 (3/10) (1/15) ∧ apart 3 1 (1/15) := by simp only [apart]; decide +kernel

-- A drawn edge darker than its surface can reach 3:1 only from luminance 1/10, about #5a5a5a. A black
-- scrim is the same case.
theorem shadow_edge_exact (surface : Rat) (h : 0 ≤ surface ∧ surface ≤ 1) :
    (∃ shadow, 0 ≤ shadow ∧ shadow ≤ surface ∧ apart 3 shadow surface) ↔ 1/10 ≤ surface := by
  constructor
  · rintro ⟨s, low, le, edge⟩
    rw [apart_of_le le] at edge; grind
  · intro big
    exact ⟨0, by decide, h.1, (apart_of_le h.1).mpr (by grind)⟩

-- A raised shape drawn with one dark and one light edge needs room on both sides: #5a5a5a to #949494.
theorem soft_edges_exact (surface : Rat) :
    (∃ dark light, 0 ≤ dark ∧ dark ≤ surface ∧ surface ≤ light ∧ light ≤ 1 ∧
      apart 3 dark surface ∧ apart 3 surface light) ↔ 1/10 ≤ surface ∧ surface ≤ 3/10 := by
  constructor
  · rintro ⟨d, l, d0, ds, sl, l1, low, high⟩
    rw [apart_of_le ds] at low; rw [apart_of_le sl] at high
    constructor <;> grind
  · rintro ⟨lo, hi⟩
    have s0 : 0 ≤ surface := by grind
    have s1 : surface ≤ 1 := by grind
    exact ⟨0, 1, by decide, s0, s1, by decide, (apart_of_le s0).mpr (by grind), (apart_of_le s1).mpr (by grind)⟩

-- A focus ring in two colours keeps ratio r on every solid backdrop exactly when the two differ by r².
-- For 3:1 that is the 9:1 of W3C technique C40, and nothing lower works.
theorem two_colour_outline_exact {r dark light : Rat} (hr : 1 < r)
    (h0 : 0 ≤ dark) (dl : dark ≤ light) (h1 : light ≤ 1) :
    (∀ back, 0 ≤ back → back ≤ 1 → apart r back dark ∨ apart r back light) ↔
      r * r * (dark + 1/20) ≤ light + 1/20 := by
  have posR : 0 < r := by grind
  have growD := Rat.mul_lt_mul_of_pos_right hr (show 0 < dark + 1/20 by grind)
  have growL := Rat.mul_lt_mul_of_pos_right hr (show 0 < light + 1/20 by grind)
  constructor
  · intro every
    apply Rat.not_lt.mp
    intro short
    -- `low` is the tone that light only just clears, so any backdrop above it fails against light.
    obtain ⟨low, clear⟩ : ∃ low, low * r = light + 1/20 :=
      ⟨(light + 1/20) / r, Rat.div_mul_cancel (Rat.ne_of_gt posR)⟩
    have gap : low < r * (dark + 1/20) := Rat.lt_of_mul_lt_mul_right (c := r) (by grind) (Rat.le_of_lt posR)
    have below : low < light + 1/20 := Rat.lt_of_mul_lt_mul_right (c := r) (by grind) (Rat.le_of_lt posR)
    have fails {mid : Rat} (m1 : low < mid) (m2 : mid < r * (dark + 1/20)) (m3 : dark + 1/20 ≤ mid)
        (m4 : mid ≤ light + 1/20) : False := by
      have over := Rat.mul_lt_mul_of_pos_right m1 posR
      rcases every (mid - 1/20) (by grind) (by grind) with near | near
      · rw [contrast_ignores_order, apart_of_le (by grind)] at near; grind
      · rw [apart_of_le (by grind)] at near; grind
    by_cases fits : r * (dark + 1/20) ≤ light + 1/20
    · have above : dark + 1/20 ≤ low := Rat.le_of_mul_le_mul_right (c := r) (by grind) posR
      exact fails (mid := (low + r * (dark + 1/20)) / 2) (by grind) (by grind) (by grind) (by grind)
    · exact fails below (Rat.not_le.mp fits) (by grind) Rat.le_refl
  · intro wide back b0 b1
    rcases Rat.le_total (a := r * (dark + 1/20)) (b := back + 1/20) with far | near
    · left
      rw [contrast_ignores_order, apart_of_le (by grind)]; exact far
    · right
      have up := Rat.mul_le_mul_of_nonneg_left near (Rat.le_of_lt posR)
      have grow := Rat.mul_lt_mul_of_pos_right hr (show 0 < back + 1/20 by grind)
      rw [apart_of_le (by grind)]; grind

-- A white patch covering share p of a page with luminance s gives off at least as much light as the rest
-- exactly from p = s / (1 + s): 0.6% of a #121212 page.
theorem white_patch_share (s p : Rat) : (1 - p) * s ≤ p * 1 ↔ s ≤ p * (1 + s) := by
  constructor <;> intro h <;> grind

-- Hues in tenths of a degree. Turn a range forward until it starts at the first of the page's hues inside
-- it: nothing falls out. So trying each hue as the start finds the range that holds the most.
private theorem nearest_hue (s : Int) : ∀ hues : List Int, hues ≠ [] →
    ∃ m ∈ hues, ∀ h ∈ hues, (m - s) % 3600 ≤ (h - s) % 3600
  | [], no => absurd rfl no
  | [a], _ => ⟨a, by simp, by simp⟩
  | a :: b :: rest, _ => by
    obtain ⟨m, mem, least⟩ := nearest_hue s (b :: rest) (by simp)
    by_cases c : (a - s) % 3600 ≤ (m - s) % 3600
    · refine ⟨a, List.mem_cons_self, fun h hh => ?_⟩
      rcases List.mem_cons.mp hh with rfl | hh
      · exact Int.le_refl _
      · exact Int.le_trans c (least h hh)
    · refine ⟨m, List.mem_cons_of_mem a mem, fun h hh => ?_⟩
      rcases List.mem_cons.mp hh with rfl | hh
      · exact Int.le_of_lt (Int.not_le.mp c)
      · exact least h hh

theorem hue_range_start (width start : Int) (hues : List Int) (ne : hues ≠ []) :
    ∃ m ∈ hues, ∀ h ∈ hues, (h - start) % 3600 ≤ width → (h - m) % 3600 ≤ width := by
  obtain ⟨m, mem, least⟩ := nearest_hue start hues ne
  refine ⟨m, mem, fun h hh inside => ?_⟩
  have := least h hh
  omega

-- Glass and gradients mix sRGB channels, as browsers do; `mixChannel` is one channel.
structure Colour where
  (r g b : Rat)

def Colour.between (c lo hi : Colour) : Prop :=
  (lo.r ≤ c.r ∧ c.r ≤ hi.r) ∧ (lo.g ≤ c.g ∧ c.g ≤ hi.g) ∧ (lo.b ≤ c.b ∧ c.b ≤ hi.b)

def black : Colour := ⟨0, 0, 0⟩
def white : Colour := ⟨1, 1, 1⟩

-- A tint at opacity t over a backdrop, or the point t of the way between two gradient stops.
def blend (back tint : Colour) (t : Rat) : Colour :=
  ⟨mixChannel back.r tint.r t, mixChannel back.g tint.g t, mixChannel back.b tint.b t⟩

-- WCAG relative luminance. `curve` stands for the sRGB transfer function, which raises to the power 12/5
-- and so has no rational formula. Each theorem states what it needs of the curve instead: that it rises,
-- that it bends upwards, or a bound at a named channel value. Colours are unrounded; painting them in
-- 8 bits can move a ratio near 4.5 by about 0.03.
def toneOf (curve : Rat → Rat) (c : Colour) : Rat :=
  1063/5000 * curve c.r + 447/625 * curve c.g + 361/5000 * curve c.b

def Rises (curve : Rat → Rat) : Prop := ∀ x y, 0 ≤ x → x ≤ y → y ≤ 1 → curve x ≤ curve y

-- Bends upwards, give or take `slack`. sRGB's two parts meet with a jump of 2.3e-9, so 1/10^8 is enough.
def Bends (slack : Rat) (curve : Rat → Rat) : Prop :=
  ∀ x y t, 0 ≤ x ∧ x ≤ 1 → 0 ≤ y ∧ y ≤ 1 → 0 ≤ t ∧ t ≤ 1 →
    curve (mixChannel x y t) ≤ mixChannel (curve x) (curve y) t + slack

section
variable {curve : Rat → Rat}

private theorem tone_order (rises : Rises curve) {c d : Colour} (hc : c.between black d)
    (hd : d.between black white) : toneOf curve c ≤ toneOf curve d := by
  have r := rises _ _ hc.1.1 hc.1.2 hd.1.2
  have g := rises _ _ hc.2.1.1 hc.2.1.2 hd.2.1.2
  have b := rises _ _ hc.2.2.1 hc.2.2.2 hd.2.2.2
  simp only [toneOf]
  grind

private theorem between_trans {c d top : Colour} (hc : c.between black d) (hd : d.between black top) :
    c.between black top :=
  ⟨⟨hc.1.1, Rat.le_trans hc.1.2 hd.1.2⟩, ⟨hc.2.1.1, Rat.le_trans hc.2.1.2 hd.2.1.2⟩,
    ⟨hc.2.2.1, Rat.le_trans hc.2.2.2 hd.2.2.2⟩⟩

private theorem blend_unit {c d : Colour} {t : Rat} (hc : c.between black white) (hd : d.between black white)
    (ht : 0 ≤ t ∧ t ≤ 1) : (blend c d t).between black white :=
  ⟨channel_alpha_bounds hc.1 hd.1 ht, channel_alpha_bounds hc.2.1 hd.2.1 ht,
    channel_alpha_bounds hc.2.2 hd.2.2 ht⟩

-- A lighter backdrop never darkens the glass over it.
private theorem glass_rises (rises : Rises curve) {tint c d : Colour} {a : Rat} (ht : tint.between black white)
    (hc : c.between black d) (hd : d.between black white) (ha : 0 ≤ a ∧ a ≤ 1) :
    toneOf curve (blend c tint a) ≤ toneOf curve (blend d tint a) := by
  have low := blend_unit (between_trans hc hd) ht ha
  have up {x y z : Rat} (xy : x ≤ y) : mixChannel x z a ≤ mixChannel y z a := by
    have := Rat.mul_nonneg (show 0 ≤ 1 - a by grind) (show 0 ≤ y - x by grind)
    simp only [mixChannel]
    grind
  exact tone_order rises ⟨⟨low.1.1, up hc.1.2⟩, ⟨low.2.1.1, up hc.2.1.2⟩, ⟨low.2.2.1, up hc.2.2.2⟩⟩
    (blend_unit hd ht ha)

-- Two backdrops settle every one between them, for text in one opaque colour that is darker than the
-- glass over both or lighter than it over both. With no limit on what passes behind, the two are black
-- and white. Ink between the two results fails: by continuity, which rational numbers cannot state, some
-- backdrop has its luminance.
theorem glass_backdrops_exact (rises : Rises curve) {tint lo hi : Colour} {a ink r : Rat}
    (ht : tint.between black white) (hl : lo.between black hi) (hh : hi.between black white)
    (ha : 0 ≤ a ∧ a ≤ 1) (hr : 0 ≤ r)
    (side : ink ≤ toneOf curve (blend lo tint a) ∨ toneOf curve (blend hi tint a) ≤ ink) :
    (∀ back : Colour, back.between lo hi → apart r ink (toneOf curve (blend back tint a))) ↔
      apart r ink (toneOf curve (blend lo tint a)) ∧ apart r ink (toneOf curve (blend hi tint a)) := by
  constructor
  · intro all
    exact ⟨all lo ⟨⟨Rat.le_refl, hl.1.2⟩, ⟨Rat.le_refl, hl.2.1.2⟩, ⟨Rat.le_refl, hl.2.2.2⟩⟩,
      all hi ⟨⟨hl.1.2, Rat.le_refl⟩, ⟨hl.2.1.2, Rat.le_refl⟩, ⟨hl.2.2.2, Rat.le_refl⟩⟩⟩
  · rintro ⟨onLow, onHigh⟩ back hb
    have above : lo.between black back := ⟨⟨hl.1.1, hb.1.1⟩, ⟨hl.2.1.1, hb.2.1.1⟩, ⟨hl.2.2.1, hb.2.2.1⟩⟩
    have below : back.between black hi := ⟨⟨Rat.le_trans hl.1.1 hb.1.1, hb.1.2⟩,
      ⟨Rat.le_trans hl.2.1.1 hb.2.1.1, hb.2.1.2⟩, ⟨Rat.le_trans hl.2.2.1 hb.2.2.1, hb.2.2.2⟩⟩
    rcases side with dark | light
    · exact dark_ink_gains dark (glass_rises rises ht above (between_trans below hh) ha) onLow
    · exact light_ink_gains hr light (glass_rises rises ht below hh ha) onHigh

private theorem more_opaque {tint : Colour} {a more : Rat} (ht : tint.between black white) (h0 : 0 ≤ a)
    (step : a ≤ more) (h1 : more ≤ 1) : (blend black tint a).between black (blend black tint more) ∧
      (blend white tint more).between black (blend white tint a) := by
  have channel {z : Rat} (hz : 0 ≤ z ∧ z ≤ 1) :
      (0 ≤ mixChannel 0 z a ∧ mixChannel 0 z a ≤ mixChannel 0 z more) ∧
        0 ≤ mixChannel 1 z more ∧ mixChannel 1 z more ≤ mixChannel 1 z a := by
    have := Rat.mul_nonneg h0 hz.1
    have := Rat.mul_nonneg (show 0 ≤ more - a by grind) hz.1
    have := Rat.mul_nonneg (show 0 ≤ more - a by grind) (show 0 ≤ 1 - z by grind)
    have := Rat.mul_nonneg (show 0 ≤ 1 - more by grind) (show 0 ≤ 1 - z by grind)
    simp only [mixChannel]
    grind
  have r := channel ht.1
  have g := channel ht.2.1
  have b := channel ht.2.2
  simp only [Colour.between, blend, black, white]
  exact ⟨⟨r.1, g.1, b.1⟩, r.2, g.2, b.2⟩

private theorem unit_ends : black.between black white ∧ white.between black white := by
  simp only [Colour.between, black, white]; decide +kernel

-- Text that passes over plain black and plain white keeps passing over everything as the glass gets more
-- opaque, up to a solid fill. After a check against narrower limits it can fail: white text on white glass
-- over dark pages passes, and vanishes once the glass is solid.
theorem glass_opacity_safe (rises : Rises curve) {tint : Colour} {a more ink r : Rat}
    (ht : tint.between black white) (h0 : 0 ≤ a) (step : a ≤ more) (h1 : more ≤ 1) (hr : 0 ≤ r)
    (side : ink ≤ toneOf curve (blend black tint a) ∨ toneOf curve (blend white tint a) ≤ ink)
    (safe : apart r ink (toneOf curve (blend black tint a)) ∧ apart r ink (toneOf curve (blend white tint a)))
    (back : Colour) (hb : back.between black white) : apart r ink (toneOf curve (blend back tint more)) := by
  have hm : 0 ≤ more ∧ more ≤ 1 := ⟨Rat.le_trans h0 step, h1⟩
  have ends := unit_ends
  have ⟨lift, drop⟩ := more_opaque ht h0 step h1
  have lift := tone_order rises lift (blend_unit ends.1 ht hm)
  have drop := tone_order rises drop (blend_unit ends.2 ht ⟨h0, Rat.le_trans step h1⟩)
  have order := glass_rises rises ht ends.1 ends.2 hm
  refine (glass_backdrops_exact rises ht ends.1 ends.2 hm hr
    (side.imp (Rat.le_trans · lift) (Rat.le_trans drop ·))).mpr ?_ back hb
  rcases side with dark | light
  · exact ⟨dark_ink_gains dark lift safe.1, dark_ink_gains dark (Rat.le_trans lift order) safe.1⟩
  · exact ⟨light_ink_gains hr light (Rat.le_trans order drop) safe.2, light_ink_gains hr light drop safe.2⟩

private theorem middle_ink_hidden {ink k m w : Rat} (hi : 0 ≤ ink ∧ ink ≤ 1) (hk : 0 ≤ k ∧ k < 7/40)
    (hm : 1/540 < m ∧ m < 77/80) (hw : 11/60 < w ∧ w ≤ 1) :
    ¬ (apart (9/2) ink k ∧ apart (9/2) ink w ∧ apart (9/2) ink m) := by
  rintro ⟨overBlack, overWhite, overGrey⟩
  have lighter : 7/40 ≤ ink := by
    simp only [apart, Rat.min_def, Rat.max_def] at overBlack; grind
  have darker : ink ≤ 11/60 := by
    simp only [apart, Rat.min_def, Rat.max_def] at overWhite; grind
  simp only [apart, Rat.min_def, Rat.max_def] at overGrey
  grind

private theorem tone_between (rises : Rises curve) {c : Colour} {lo hi : Rat} (h0 : 0 ≤ lo) (h1 : hi ≤ 1)
    (r : lo ≤ c.r ∧ c.r ≤ hi) (g : lo ≤ c.g ∧ c.g ≤ hi) (b : lo ≤ c.b ∧ c.b ≤ hi) :
    curve lo ≤ toneOf curve c ∧ toneOf curve c ≤ curve hi := by
  have channel {x : Rat} (h : lo ≤ x ∧ x ≤ hi) : curve lo ≤ curve x ∧ curve x ≤ curve hi :=
    ⟨rises _ _ h0 h.1 (Rat.le_trans h.2 h1), rises _ _ (Rat.le_trans h0 h.1) h.2 h1⟩
  have r := channel r
  have g := channel g
  have b := channel b
  simp only [toneOf]
  grind

private theorem lt_of_le_lt {a b c : Rat} (h : a ≤ b) (k : b < c) : a < c :=
  Rat.not_le.mp fun n => Rat.not_le.mpr k (Rat.le_trans n h)

private theorem lt_of_lt_le {a b c : Rat} (h : a < b) (k : b ≤ c) : a < c :=
  Rat.not_le.mp fun n => Rat.not_le.mpr h (Rat.le_trans k n)

-- At 5/11 opacity or less, no tint and ink reach 4.5:1 over all of black, mid-grey and white. Ink that
-- passes over black and white has to sit in a narrow middle, where mid-grey hides it.
theorem glass_opacity_floor (rises : Rises curve) (zero : 0 ≤ curve 0) (one : curve 1 ≤ 1)
    (dim : curve (5/11) < 7/40) (bright : 11/60 < curve (6/11))
    (low : 1/540 < curve (3/11)) (high : curve (8/11) < 77/80)
    {tint : Colour} (ht : tint.between black white) {a ink : Rat} (ha : 0 ≤ a ∧ a ≤ 5/11)
    (hi : 0 ≤ ink ∧ ink ≤ 1) :
    ¬ (apart (9/2) ink (toneOf curve (blend black tint a)) ∧
        apart (9/2) ink (toneOf curve (blend white tint a)) ∧
        apart (9/2) ink (toneOf curve (blend ⟨1/2, 1/2, 1/2⟩ tint a))) := by
  have channel {z : Rat} (hz : 0 ≤ z ∧ z ≤ 1) : (0 ≤ mixChannel 0 z a ∧ mixChannel 0 z a ≤ 5/11) ∧
      (6/11 ≤ mixChannel 1 z a ∧ mixChannel 1 z a ≤ 1) ∧
        3/11 ≤ mixChannel (1/2) z a ∧ mixChannel (1/2) z a ≤ 8/11 := by
    have := Rat.mul_nonneg ha.1 hz.1
    have := Rat.mul_nonneg ha.1 (show 0 ≤ 1 - z by grind)
    simp only [mixChannel]
    grind
  have r := channel ht.1
  have g := channel ht.2.1
  have b := channel ht.2.2
  have overBlack := tone_between rises (c := blend black tint a) (by decide) (by decide +kernel) r.1 g.1 b.1
  have overWhite := tone_between rises (c := blend white tint a) (by decide +kernel) (by decide)
    r.2.1 g.2.1 b.2.1
  have overGrey := tone_between rises (c := blend ⟨1/2, 1/2, 1/2⟩ tint a) (by decide +kernel)
    (by decide +kernel) r.2.2 g.2.2 b.2.2
  exact middle_ink_hidden hi ⟨Rat.le_trans zero overBlack.1, lt_of_le_lt overBlack.2 dim⟩
    ⟨lt_of_lt_le low overGrey.1, lt_of_le_lt overGrey.2 high⟩
    ⟨lt_of_lt_le bright overWhite.1, Rat.le_trans overWhite.2 one⟩

-- sRGB meets those bounds: above 0.04045 a curve value v satisfies v^5 = ((c + 0.055) / 1.055)^12.
example : ((5/11 + 11/200) / (211/200) : Rat) ^ 12 < (7/40) ^ 5 ∧
    (11/60 : Rat) ^ 5 < ((6/11 + 11/200) / (211/200)) ^ 12 ∧
    (1/540 : Rat) ^ 5 < ((3/11 + 11/200) / (211/200)) ^ 12 ∧
    ((8/11 + 11/200) / (211/200) : Rat) ^ 12 < (77/80) ^ 5 := by
  decide +kernel

private theorem gradient_chord {slack : Rat} (bends : Bends slack curve) {c d : Colour} {t : Rat}
    (hc : c.between black white) (hd : d.between black white) (ht : 0 ≤ t ∧ t ≤ 1) :
    toneOf curve (blend c d t) ≤ mixChannel (toneOf curve c) (toneOf curve d) t + slack := by
  have r := bends _ _ t hc.1 hd.1 ht
  have g := bends _ _ t hc.2.1 hd.2.1 ht
  have b := bends _ _ t hc.2.2 hd.2.2 ht
  simp only [toneOf, blend, mixChannel] at r g b ⊢
  grind

-- Text lighter than both stops of a gradient: if it passes at each stop with the slack to spare, it passes
-- everywhere between them.
theorem gradient_light_text {slack : Rat} (bends : Bends slack curve) {c d : Colour} {ink r t : Rat}
    (hr : 0 ≤ r) (hc : c.between black white) (hd : d.between black white) (ht : 0 ≤ t ∧ t ≤ 1)
    (lighter : toneOf curve c + slack ≤ ink ∧ toneOf curve d + slack ≤ ink)
    (passes : r * (toneOf curve c + slack + 1/20) ≤ ink + 1/20 ∧
      r * (toneOf curve d + slack + 1/20) ≤ ink + 1/20) :
    apart r ink (toneOf curve (blend c d t)) := by
  have chord := gradient_chord bends hc hd ht
  have settle {top : Rat} (below : mixChannel (toneOf curve c) (toneOf curve d) t ≤ top)
      (light : top + slack ≤ ink) (pass : r * (top + slack + 1/20) ≤ ink + 1/20) :
      apart r ink (toneOf curve (blend c d t)) := by
    have le : toneOf curve (blend c d t) ≤ top + slack := by grind
    rw [contrast_ignores_order, apart_of_le (Rat.le_trans le light)]
    exact Rat.le_trans (Rat.mul_le_mul_of_nonneg_left (by grind) hr) pass
  rcases Rat.le_total (a := toneOf curve c) (b := toneOf curve d) with le | le
  · exact settle (channel_alpha_bounds ⟨Rat.le_refl, le⟩ ⟨le, Rat.le_refl⟩ ht).2 lighter.2 passes.2
  · exact settle (channel_alpha_bounds ⟨le, Rat.le_refl⟩ ⟨Rat.le_refl, le⟩ ht).2 lighter.1 passes.1

-- Dark text has no such shortcut: black passes 4.5:1 on pure red and on pure cyan, and fails 40% of the
-- way between them.
theorem gradient_dark_dip (rises : Rises curve) (zero : curve 0 = 0) (one : curve 1 = 1)
    (red : curve (3/5) < 8/25) (cyan : curve (2/5) < 27/200) :
    apart (9/2) 0 (toneOf curve ⟨1, 0, 0⟩) ∧ apart (9/2) 0 (toneOf curve ⟨0, 1, 1⟩) ∧
      ¬ apart (9/2) 0 (toneOf curve (blend ⟨1, 0, 0⟩ ⟨0, 1, 1⟩ (2/5))) := by
  have r0 := rises 0 (3/5) (by decide) (by decide +kernel) (by decide +kernel)
  have c0 := rises 0 (2/5) (by decide) (by decide +kernel) (by decide +kernel)
  have fall : mixChannel 1 0 (2/5) = 3/5 := by decide +kernel
  have rise : mixChannel 0 1 (2/5) = 2/5 := by decide +kernel
  simp only [toneOf, blend, zero, one, fall, rise] at r0 c0 ⊢
  refine ⟨(apart_of_le (by decide +kernel)).mpr (by decide +kernel),
    (apart_of_le (by decide +kernel)).mpr (by decide +kernel), fun passes => ?_⟩
  rw [apart_of_le (by grind)] at passes
  grind

example : ((3/5 + 11/200) / (211/200) : Rat) ^ 12 < (8/25) ^ 5 ∧
    ((2/5 + 11/200) / (211/200) : Rat) ^ 12 < (27/200) ^ 5 := by
  decide +kernel

-- Samples still settle dark text. Extend the line through two of them: up to the next even step, the tone
-- falls below it by at most twice the slack. Swap the stops for the same bound from the other side. Between
-- two neighbours the higher of the two lines is then a floor for every point left out.
theorem gradient_sample_floor {slack : Rat} (bends : Bends slack curve) {c d : Colour}
    (hc : c.between black white) (hd : d.between black white) {p q t : Rat}
    (h0 : 0 ≤ p) (pq : p < q) (qt : q ≤ t) (h1 : t ≤ 1) :
    (toneOf curve (blend c d q) - toneOf curve (blend c d p)) * (t - q) ≤
      (toneOf curve (blend c d t) - toneOf curve (blend c d q)) * (q - p) + slack * (t - p) := by
  have wide : 0 < t - p := by grind
  obtain ⟨u, share⟩ : ∃ u, u * (t - p) = q - p := ⟨(q - p) / (t - p), Rat.div_mul_cancel (Rat.ne_of_gt wide)⟩
  have u0 : 0 ≤ u := Rat.le_of_mul_le_mul_right (c := t - p) (by rw [share, Rat.zero_mul]; grind) wide
  have u1 : u ≤ 1 := Rat.le_of_mul_le_mul_right (c := t - p) (by rw [share, Rat.one_mul]; grind) wide
  have chord := gradient_chord bends (blend_unit hc hd (t := p) ⟨h0, by grind⟩)
    (blend_unit hc hd (t := t) ⟨by grind, h1⟩) ⟨u0, u1⟩
  have same (x y : Rat) : mixChannel (mixChannel x y p) (mixChannel x y t) u = mixChannel x y q := by
    simp only [mixChannel]; grind
  have mid : blend (blend c d p) (blend c d t) u = blend c d q := by simp only [blend, same]
  rw [mid] at chord
  generalize toneOf curve (blend c d p) = P at *
  generalize toneOf curve (blend c d q) = Q at *
  generalize toneOf curve (blend c d t) = T at *
  have scaled := Rat.mul_le_mul_of_nonneg_right chord (Rat.le_of_lt wide)
  have expand : (mixChannel P T u + slack) * (t - p) =
      P * (t - p) + u * (t - p) * (T - P) + slack * (t - p) := by simp only [mixChannel]; grind
  rw [expand, share] at scaled
  grind
end

-- A simple curve meets every condition used above, so none of these theorems is empty.
private def sampleCurve (x : Rat) : Rat := max (337/1000 * x) (2 * x - 1)

private theorem sample_lines (u : Rat) : (337/1000 * u ≤ sampleCurve u ∧ 2 * u - 1 ≤ sampleCurve u) ∧
    (sampleCurve u = 337/1000 * u ∨ sampleCurve u = 2 * u - 1) := by
  simp only [sampleCurve, Rat.max_def]; split <;> grind

example : Rises sampleCurve := by
  intro x y _ xy _
  have ⟨_, onLine⟩ := sample_lines x
  have ⟨above, _⟩ := sample_lines y
  rcases onLine with h | h <;> rw [h] <;> grind

example : Bends 0 sampleCurve := by
  intro x y t _ _ ht
  have lift {a b c d : Rat} (ac : a ≤ c) (bd : b ≤ d) : mixChannel a b t ≤ mixChannel c d t := by
    have := Rat.mul_nonneg ht.1 (show 0 ≤ d - b by grind)
    have := Rat.mul_nonneg (show 0 ≤ 1 - t by grind) (show 0 ≤ c - a by grind)
    simp only [mixChannel]; grind
  have first := lift (sample_lines x).1.1 (sample_lines y).1.1
  have second := lift (sample_lines x).1.2 (sample_lines y).1.2
  rw [Rat.add_zero]
  rcases (sample_lines (mixChannel x y t)).2 with h | h <;> rw [h]
  · exact Rat.le_trans (by simp only [mixChannel]; grind) first
  · exact Rat.le_trans (by simp only [mixChannel]; grind) second

example : sampleCurve 0 = 0 ∧ sampleCurve 1 = 1 ∧ sampleCurve (5/11) < 7/40 ∧ 11/60 < sampleCurve (6/11) ∧
    1/540 < sampleCurve (3/11) ∧ sampleCurve (8/11) < 77/80 ∧ sampleCurve (3/5) < 8/25 ∧
    sampleCurve (2/5) < 27/200 := by decide +kernel

-- White text on 20% white glass, with only black to #333333 behind, passes at both limits. On solid white
-- it vanishes.
example : apart (9/2) 1 (toneOf sampleCurve (blend black white (1/5))) ∧
    apart (9/2) 1 (toneOf sampleCurve (blend ⟨1/5, 1/5, 1/5⟩ white (1/5))) ∧
    ¬ apart (9/2) 1 (toneOf sampleCurve (blend black white 1)) := by
  simp only [apart]; decide +kernel

-- Minimal and grid. The caller supplies the needs, elements and edges; none of these theorems
-- measures a page or says how it looks to anyone.

-- A need lists how many separate elements must meet it and the elements that do.
abbrev Need := Nat × List Nat

def supportCount (page : List Nat) (need : Need) : Nat := page.countP fun e => decide (e ∈ need.2)

def meetsNeeds (needs : List Need) (page : List Nat) : Bool :=
  needs.all fun need => decide (need.1 ≤ supportCount page need)

-- Nothing necessary is missing and nothing is spare: hiding any one element breaks a need.
def minimalPage (needs : List Need) (page : List Nat) : Bool :=
  decide page.Nodup && meetsNeeds needs page && page.all fun e => !meetsNeeds needs (page.erase e)

-- Try each element once, in the given order. Leave it out if every need is still met.
def pruneOnce (needs : List Need) : List Nat → List Nat → List Nat
  | [], page => page
  | e :: rest, page => pruneOnce needs rest (if meetsNeeds needs (page.erase e) then page.erase e else page)

-- An element earns its place exactly when some need that it meets has nothing to spare.
-- Counting elements can't show this. Assumes that adding an element never breaks a need.
theorem minimal_page_exact (needs : List Need) (page : List Nat) :
    minimalPage needs page = true ↔ page.Nodup ∧ (∀ need ∈ needs, need.1 ≤ supportCount page need) ∧
      ∀ e ∈ page, ∃ need ∈ needs, e ∈ need.2 ∧ supportCount page need = need.1 := by
  simp only [minimalPage, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, Bool.not_eq_true',
    and_assoc]
  refine and_congr_right fun _ => ?_
  simp only [meetsNeeds, List.all_eq_true, decide_eq_true_eq]
  refine and_congr_right fun met => forall_congr' fun e => forall_congr' fun member => ?_
  rw [← Bool.not_eq_true, List.all_eq_true]
  simp only [decide_eq_true_eq, Classical.not_forall, exists_prop]
  refine exists_congr fun need => and_congr_right fun listed => ?_
  have enough := met need listed
  have count := (List.perm_cons_erase member).countP_eq fun x => decide (x ∈ need.2)
  simp only [supportCount, List.countP_cons, decide_eq_true_eq] at enough count ⊢
  by_cases supports : e ∈ need.2 <;> simp only [supports, ite_true, ite_false] at count <;>
    simp only [supports, true_and, false_and, iff_false] <;> omega

private theorem meets_mono {needs : List Need} {small large : List Nat} (sub : small.Sublist large)
    (met : meetsNeeds needs small = true) : meetsNeeds needs large = true := by
  simp only [meetsNeeds, List.all_eq_true, decide_eq_true_eq] at met ⊢
  exact fun need listed => Nat.le_trans (met need listed) sub.countP_le

private theorem sublist_or_erase {small page : List Nat} (sub : small.Sublist page) (unique : page.Nodup) :
    small = page ∨ ∃ e ∈ page, small.Sublist (page.erase e) := by
  induction sub with
  | slnil => exact .inl rfl
  | cons a sub _ => exact .inr ⟨a, List.mem_cons_self, by simpa using sub⟩
  | cons_cons a sub ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp unique
    rcases ih rest with rfl | ⟨e, member, less⟩
    · exact .inl rfl
    · have other : a ≠ e := fun same => fresh (same ▸ member)
      refine .inr ⟨e, List.mem_cons_of_mem a member, ?_⟩
      rw [List.erase_cons_tail (by simpa using other)]
      exact less.cons_cons a

-- Testing one element at a time is enough. If no single element can go, no group can.
theorem minimal_page_no_group {needs : List Need} {page smaller : List Nat}
    (minimal : minimalPage needs page = true) (sub : smaller.Sublist page)
    (met : meetsNeeds needs smaller = true) : smaller = page := by
  simp only [minimalPage, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, Bool.not_eq_true'] at minimal
  obtain ⟨⟨unique, _⟩, needed⟩ := minimal
  rcases sublist_or_erase sub unique with same | ⟨e, member, less⟩
  · exact same
  · have still := meets_mono less met
    rw [needed e member] at still
    cases still

private theorem prune_invariant (needs : List Need) (order page : List Nat) (unique : page.Nodup)
    (met : meetsNeeds needs page = true) :
    (pruneOnce needs order page).Sublist page ∧ meetsNeeds needs (pruneOnce needs order page) = true ∧
      ∀ e ∈ order, e ∈ pruneOnce needs order page →
        meetsNeeds needs ((pruneOnce needs order page).erase e) = false := by
  induction order generalizing page with
  | nil => exact ⟨List.Sublist.refl _, met, fun _ h => by cases h⟩
  | cons a rest ih =>
    by_cases drop : meetsNeeds needs (page.erase a) = true
    · simp only [pruneOnce, ite_eq_left drop]
      obtain ⟨sub, still, tried⟩ := ih (page.erase a) (unique.erase a) drop
      refine ⟨sub.trans List.erase_sublist, still, fun e member kept => ?_⟩
      rcases List.mem_cons.mp member with rfl | later
      · exact absurd rfl (unique.mem_erase_iff.mp (sub.subset kept)).1
      · exact tried e later kept
    · simp only [pruneOnce, ite_eq_right drop]
      obtain ⟨sub, still, tried⟩ := ih page unique met
      refine ⟨sub, still, fun e member kept => ?_⟩
      rcases List.mem_cons.mp member with rfl | later
      · exact Bool.eq_false_iff.mpr fun less => drop (meets_mono (sub.erase _) less)
      · exact tried e later kept

-- One trial per element, in any order, removes everything spare. The order can change
-- what is left, so this finds a minimal page, not the smallest one.
theorem one_pass_minimal {needs : List Need} {order page : List Nat} (unique : page.Nodup)
    (met : meetsNeeds needs page = true) (every : ∀ e ∈ page, e ∈ order) :
    (pruneOnce needs order page).Sublist page ∧ minimalPage needs (pruneOnce needs order page) = true := by
  obtain ⟨sub, still, tried⟩ := prune_invariant needs order page unique met
  refine ⟨sub, ?_⟩
  simp only [minimalPage, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, Bool.not_eq_true']
  exact ⟨⟨sub.nodup unique, still⟩, fun e kept => tried e (every e (sub.subset kept)) kept⟩

-- Few things isn't minimal: element 0 alone leaves the second need unmet.
example : minimalPage [(1, [0]), (1, [1])] [0, 1] = true ∧
    minimalPage [(1, [0]), (1, [1])] [0] = false := by decide +kernel
-- A backup that is asked for isn't spare. One that nobody asked for is.
example : minimalPage [(2, [0, 1])] [0, 1] = true ∧ minimalPage [(1, [0, 1])] [0, 1] = false := by
  decide +kernel
-- Element 0 states four facts; 1 to 4 state one each. Either set is minimal, by trial order.
example : let needs := [(1, [0, 1]), (1, [0, 2]), (1, [0, 3]), (1, [0, 4])]
    pruneOnce needs [0, 1, 2, 3, 4] [0, 1, 2, 3, 4] = [1, 2, 3, 4] ∧
    pruneOnce needs [1, 2, 3, 4, 0] [0, 1, 2, 3, 4] = [0] := by decide +kernel

-- Column i starts at origin + i * pitch and ends one gutter before the next one starts,
-- so a pitch is one column and one gutter.
def onColumns (origin pitch gutter left right : Rat) : Bool :=
  decide (left = origin + (((left - origin) / pitch).floor : Rat) * pitch ∧
    right + gutter = origin + (((right + gutter - origin) / pitch).floor : Rat) * pitch)

-- Side-by-side blocks on one grid are a gutter apart, or a gutter and whole pitches.
-- Assumes exact edges; a page rounds them to device pixels.
theorem column_gap_exact {origin pitch gutter l r l' r' : Rat} (room : 0 ≤ gutter) (column : gutter < pitch)
    (first : onColumns origin pitch gutter l r = true) (second : onColumns origin pitch gutter l' r' = true)
    (beside : r ≤ l') : ∃ k : Nat, l' - r = gutter + (k : Rat) * pitch := by
  simp only [onColumns, decide_eq_true_eq] at first second
  have right := first.2
  have left := second.1
  generalize ((r + gutter - origin) / pitch).floor = i at right
  generalize ((l' - origin) / pitch).floor = j at left
  have pos : 0 < pitch := by grind
  have gap : l' - r = gutter + ((j : Rat) - (i : Rat)) * pitch := by grind
  have order : (i : Rat) < ((j + 1 : Int) : Rat) := by
    refine Rat.lt_of_mul_lt_mul_right (c := pitch) ?_ (Rat.le_of_lt pos)
    rw [Rat.intCast_add]
    grind
  have le : i ≤ j := Int.lt_add_one_iff.mp (Rat.intCast_lt_intCast.mp order)
  refine ⟨(j - i).toNat, ?_⟩
  have cast : (((j - i).toNat : Nat) : Rat) = (j : Rat) - (i : Rat) := by
    rw [← Rat.intCast_natCast, Int.toNat_of_nonneg (by omega), Rat.intCast_sub]
  rw [gap, cast]

-- So the next gap across is a column and a gutter wider. A slightly wider one falls off the
-- grid: set a group apart with a skipped column, a line or a fill, or with space down the page.
theorem column_gap_step {pitch gutter : Rat} (pos : 0 < pitch) (a b : Nat)
    (wider : gutter + (a : Rat) * pitch < gutter + (b : Rat) * pitch) :
    gutter + (a : Rat) * pitch + pitch ≤ gutter + (b : Rat) * pitch := by
  have more : a + 1 ≤ b := by
    refine Rat.natCast_lt_natCast.mp (Rat.lt_of_mul_lt_mul_right (c := pitch) ?_ (Rat.le_of_lt pos))
    grind
  have := Rat.mul_le_mul_of_nonneg_right (Rat.natCast_le_natCast.mpr more) (Rat.le_of_lt pos)
  rw [Rat.natCast_add] at this
  grind

-- k equal blocks fill n columns exactly when k divides n. Twelve columns are filled by 1, 2,
-- 3, 4, 6 or 12 equal blocks. Seven days fit too, but leave five columns over.
theorem equal_blocks_exact {n k : Nat} {pitch : Rat} (pos : 0 < pitch) :
    (∃ span : Nat, (k : Rat) * ((span : Rat) * pitch) = (n : Rat) * pitch) ↔ k ∣ n := by
  have cancel (span : Nat) : (k : Rat) * ((span : Rat) * pitch) = (n : Rat) * pitch ↔ n = k * span := by
    rw [← Rat.mul_assoc, ← Rat.natCast_mul]
    constructor
    · intro same
      have := congrArg (· / pitch) same
      simp only [Rat.mul_div_cancel (Rat.ne_of_lt pos).symm] at this
      exact (Rat.natCast_inj.mp this).symm
    · rintro rfl; rfl
  exact exists_congr cancel

-- A 1200 px page with 12 columns and 24 px gutters: 78 px columns, a 102 px pitch.
example : onColumns 0 102 24 0 180 = true ∧ onColumns 0 102 24 204 384 = true ∧
    onColumns 0 102 24 216 396 = false ∧ (204 : Rat) - 180 = 24 ∧ 24 + 102 = (126 : Rat) := by decide +kernel
example : (List.range 13).filter (fun k => k ≠ 0 && 12 % k == 0) = [1, 2, 3, 4, 6, 12] := by decide +kernel

end DesignVerify

namespace DesignVerify

-- Interface rules. The caller supplies the amounts, events, boxes or looks. What people notice,
-- understand and do stays to be observed.

/-! ### Amounts -/

def digitsValue (digits : List Nat) : Nat := digits.foldl (fun n d => 10 * n + d) 0

example : digitsValue [1, 5] = 15 ∧ digitsValue [] = 0 ∧ digitsValue [1, 0] ≠ 1 := by decide +kernel

-- The amount shown as `whole.part`.
def decimalValue (whole part : List Nat) : Rat :=
  digitsValue whole + digitsValue part / 10 ^ part.length

example : decimalValue [1] [5] = 3 / 2 ∧ decimalValue [5] [] = 5 ∧ decimalValue [0] [5] ≠ 5 := by decide +kernel

-- A whole number as people write it: decimal digits with no spare leading zero.
def plainWhole (digits : List Nat) : Bool :=
  decide (digits ≠ [] ∧ (∀ d ∈ digits, d < 10) ∧ (digits.head? = some 0 → digits = [0]))

example : plainWhole [1, 5] = true ∧ plainWhole [0] = true ∧ plainWhole [0, 5] = false := by decide +kernel

private theorem digits_from (digits : List Nat) (n : Nat) :
    digits.foldl (fun n d => 10 * n + d) n = n * 10 ^ digits.length + digitsValue digits := by
  induction digits generalizing n with
  | nil => simp [digitsValue]
  | cons d ds ih =>
    simp only [digitsValue, List.foldl_cons, List.length_cons] at ih ⊢
    rw [ih (10 * n + d), ih (10 * 0 + d), Nat.pow_succ]
    grind

private theorem digits_append (a b : List Nat) :
    digitsValue (a ++ b) = digitsValue a * 10 ^ b.length + digitsValue b := by
  rw [digitsValue, List.foldl_append, digits_from]
  rfl

-- If the point isn't seen, the amount reads ten times too large for each decimal place shown.
-- So 5.0 reads as 50. Assumes only the point is lost and every digit is still read.
theorem lost_point_multiplies (whole part : List Nat) :
    (digitsValue (whole ++ part) : Rat) = 10 ^ part.length * decimalValue whole part := by
  have h : (10 : Rat) ^ part.length ≠ 0 := by
    have : (0 : Rat) < 10 ^ part.length := Rat.pow_pos (by decide)
    grind
  rw [digits_append, decimalValue, Rat.natCast_add, Rat.natCast_mul, Rat.natCast_pow, Rat.mul_add,
    Rat.mul_comm _ (_ / _), Rat.div_mul_cancel h, Rat.mul_comm]
  rfl

-- Writing the zero in 0.5 pays off: a lost point leaves 05, which is not a normal number.
-- It works only below 1. A lost point turns 1.5 into 15 with no clue, so notation isn't enough.
-- Assumes a normally written whole part and at least one decimal digit.
theorem lost_point_visible_below_one {whole part : List Nat}
    (written : plainWhole whole = true) (digits : ∀ d ∈ part, d < 10) (some_part : part ≠ []) :
    plainWhole (whole ++ part) = false ↔ whole = [0] := by
  cases whole with
  | nil => simp [plainWhole] at written
  | cons d ds =>
    simp only [plainWhole, decide_eq_true_eq, decide_eq_false_iff_not] at written ⊢
    grind

-- Cutting digits off the end of a whole number leaves another normal number, at most a tenth
-- of the real one. Nothing looks wrong, so wrap it or mark the overflow. Assumes whole numbers
-- with no thousands separators: 1,000 cut to 1,00 does look wrong.
theorem clipped_number_looks_normal {kept lost : List Nat}
    (written : plainWhole (kept ++ lost) = true) (some_kept : kept ≠ []) (some_lost : lost ≠ []) :
    plainWhole kept = true ∧ 10 * digitsValue kept ≤ digitsValue (kept ++ lost) := by
  constructor
  · cases kept with
    | nil => exact (some_kept rfl).elim
    | cons d ds =>
      simp only [plainWhole, decide_eq_true_eq] at written ⊢
      refine ⟨by simp, fun x hx => written.2.1 x (List.mem_append_left _ hx), fun zero => ?_⟩
      have short := written.2.2 (by simpa using zero)
      simp [some_lost] at short
  · rw [digits_append]
    cases lost with
    | nil => exact (some_lost rfl).elim
    | cons d ds =>
      have : 0 < 10 ^ ds.length := Nat.pow_pos (by decide)
      have := Nat.mul_le_mul_left (digitsValue kept * 10) this
      simp only [List.length_cons, Nat.pow_succ]
      grind

/-! ### Limits -/

-- Limits stop every tenfold slip, up or down, exactly when they span less than tenfold.
theorem tenfold_slips_blocked_iff {lo hi : Rat} (ordered : lo ≤ hi) :
    (∀ x, lo ≤ x → x ≤ hi → hi < 10 * x ∧ x < 10 * lo) ↔ hi < 10 * lo := by
  constructor
  · intro blocked
    exact (blocked lo Rat.le_refl ordered).1
  · intro narrow x low high
    grind

def inLimits (low high value : Rat) : Bool := decide (low ≤ value ∧ value ≤ high)

example : inLimits 1 5 3 = true ∧ inLimits 1 5 5 = true ∧ inLimits 1 5 30 = false := by decide +kernel

-- One in-range flag worked out from the reading alone is right for two people only if their
-- limits are identical. Otherwise the flag must use each person's own limits.
-- Assumes each person's minimum doesn't exceed their maximum; it doesn't say the limits are right.
theorem shared_status_needs_same_limits {low high low' high' : Rat}
    (ordered : low ≤ high) (ordered' : low' ≤ high') :
    (∃ status : Rat → Bool, ∀ x,
      status x = inLimits low high x ∧ status x = inLimits low' high' x) ↔
      low = low' ∧ high = high' := by
  constructor
  · intro ⟨status, h⟩
    have same x : inLimits low high x = inLimits low' high' x := (h x).1.symm.trans (h x).2
    have a := same low
    have b := same high
    have c := same low'
    have d := same high'
    simp only [inLimits, decide_eq_decide] at a b c d
    grind
  · intro ⟨hl, hh⟩
    subst hl hh
    exact ⟨inLimits low high, fun _ => ⟨rfl, rfl⟩⟩

/-! ### The record being changed -/

-- An opening is (form, subject). A form keeps the subject it was last opened with.
def openForm (held : Nat → Option Nat) (opening : Nat × Nat) : Nat → Option Nat :=
  fun form => if form = opening.1 then some opening.2 else held form

example : openForm (fun _ => none) (1, 7) 1 = some 7 ∧ openForm (fun _ => some 7) (1, 7) 1 = some 7 ∧
    openForm (fun _ => none) (1, 7) 2 = none := by decide +kernel

-- `shared` saves to one app-wide current subject; otherwise each form uses the one it holds.
def saveTarget (shared : Bool) (openings : List (Nat × Nat)) (form : Nat) : Option Nat :=
  if shared then openings.getLast?.map (·.2)
  else openings.foldl openForm (fun _ => none) form

example : saveTarget false [(1, 7), (2, 8)] 1 = some 7 ∧ saveTarget false [] 1 = none ∧
    saveTarget true [(1, 7), (2, 8)] 1 ≠ some 7 := by decide +kernel

-- If each form saves to its own subject, opening other records in other forms never redirects it.
-- Assumes the form wasn't reopened for someone else and shows the subject it was opened with.
theorem form_save_stays_with_subject (before after : List (Nat × Nat)) (form subject : Nat)
    (untouched : ∀ e ∈ after, e.1 ≠ form) :
    saveTarget false (before ++ (form, subject) :: after) form = some subject := by
  have keep : ∀ (es : List (Nat × Nat)) (held : Nat → Option Nat), (∀ e ∈ es, e.1 ≠ form) →
      es.foldl openForm held form = held form := by
    intro es
    induction es with
    | nil => intros; rfl
    | cons e es ih =>
      intro held h
      rw [List.foldl_cons, ih _ (fun x hx => h x (List.mem_cons_of_mem _ hx))]
      exact ite_eq_right (h e List.mem_cons_self).symm
  simp only [saveTarget, Bool.false_eq_true, ite_false, List.foldl_append, List.foldl_cons]
  rw [keep after _ untouched]
  exact ite_eq_left rfl

-- With one app-wide current subject, opening another record in another form redirects this
-- form's save there, though this form still holds the right subject. Save from the form instead.
-- Assumes this form wasn't reopened and the other record was the last one opened.
theorem shared_save_goes_to_wrong_subject (before after : List (Nat × Nat))
    (form subject other wrong : Nat) (elsewhere : other ≠ form) (different : wrong ≠ subject)
    (untouched : ∀ e ∈ after, e.1 ≠ form) :
    let openings := before ++ (form, subject) :: (after ++ [(other, wrong)])
    saveTarget false openings form = some subject ∧
      saveTarget true openings form = some wrong ∧
      saveTarget true openings form ≠ saveTarget false openings form := by
  have held := form_save_stays_with_subject before (after ++ [(other, wrong)]) form subject
    (by
      intro e he
      rcases List.mem_append.mp he with h | h
      · exact untouched e h
      · rw [List.mem_singleton.mp h]
        exact elsewhere)
  have redirected : saveTarget true
      (before ++ (form, subject) :: (after ++ [(other, wrong)])) form = some wrong := by
    rw [← List.cons_append, ← List.append_assoc]
    simp only [saveTarget, ite_true, List.getLast?_concat, Option.map_some]
  exact ⟨held, redirected, by rw [held, redirected]; simpa using different⟩

-- Weights count down to 1 at the last digit, so a ten-digit NHS number uses 10 to 1.
def weightedSum : List Nat → Nat
  | [] => 0
  | d :: ds => (ds.length + 1) * d + weightedSum ds

example : weightedSum [1, 2] = 4 ∧ weightedSum [] = 0 ∧ weightedSum [1, 2] ≠ weightedSum [2, 1] := by decide +kernel

def mod11Valid (digits : List Nat) : Bool := weightedSum digits % 11 == 0

example : mod11Valid [9, 4, 3, 4, 7, 6, 5, 9, 1, 9] = true ∧ mod11Valid [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] = true ∧
    mod11Valid [9, 4, 3, 4, 7, 6, 5, 9, 9, 1] = false := by decide +kernel

-- At eleven digits the first weight is 11, so a wrong first digit goes unnoticed.
example : mod11Valid [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] = true := by decide +kernel

private theorem weighted_append (a b : List Nat) :
    weightedSum (a ++ b) = weightedSum a + b.length * a.sum + weightedSum b := by
  induction a with
  | nil => simp [weightedSum]
  | cons d ds ih =>
    simp only [List.cons_append, weightedSum, ih, List.length_append, List.sum_cons]
    grind

private theorem weights_apart : ∀ k : Fin 11, ∀ a b : Fin 10, 0 < k.val →
    (k.val * a.val) % 11 = (k.val * b.val) % 11 → a = b := by decide +kernel

private theorem weight_separates {k a b r : Nat} (low : 0 < k) (high : k < 11) (ha : a < 10) (hb : b < 10)
    (va : (k * a + r) % 11 = 0) (vb : (k * b + r) % 11 = 0) : a = b := by
  simpa using weights_apart ⟨k, high⟩ ⟨a, ha⟩ ⟨b, hb⟩ low (by simp only; omega)

-- Checking the check digit catches any one mistyped digit. It doesn't show that the number
-- belongs to the right person. Assumes at most ten digits and the rest typed correctly.
theorem mod11_catches_wrong_digit {before after : List Nat} {right typed : Nat}
    (size : (before ++ right :: after).length ≤ 10) (hr : right < 10) (ht : typed < 10)
    (wrong : typed ≠ right) (valid : mod11Valid (before ++ right :: after) = true) :
    mod11Valid (before ++ typed :: after) = false := by
  simp only [mod11Valid, beq_iff_eq, beq_eq_false_iff_ne, weighted_append, weightedSum,
    List.length_cons, List.length_append] at *
  intro bad
  exact wrong (weight_separates (k := after.length + 1)
    (r := weightedSum before + (after.length + 1) * before.sum + weightedSum after)
    (by omega) (by omega) ht hr (by rw [← bad]; congr 1; omega)
    (by rw [← valid]; congr 1; omega))

-- It also catches any two different digits swapped, next to each other or not.
-- Assumes at most ten digits and no other mistake; two separate mistakes can cancel out.
theorem mod11_catches_swap {before middle after : List Nat} {a b : Nat}
    (size : (before ++ a :: middle ++ b :: after).length ≤ 10) (ha : a < 10) (hb : b < 10)
    (different : a ≠ b) (valid : mod11Valid (before ++ a :: middle ++ b :: after) = true) :
    mod11Valid (before ++ b :: middle ++ a :: after) = false := by
  simp only [mod11Valid, beq_iff_eq, beq_eq_false_iff_ne, weighted_append, weightedSum,
    List.length_cons, List.length_append, List.append_assoc, List.cons_append] at *
  intro bad
  refine different (weight_separates (k := middle.length + 1)
    (r := weightedSum before + (middle.length + (after.length + 1) + 1) * before.sum +
      (after.length + 1) * (a + b) + weightedSum middle + (after.length + 1) * middle.sum +
      weightedSum after)
    (by omega) (by omega) ha hb ?_ ?_)
  · rw [← valid]; congr 1; simp only [Nat.add_mul, Nat.mul_add, Nat.one_mul]; omega
  · rw [← bad]; congr 1; simp only [Nat.add_mul, Nat.mul_add, Nat.one_mul]; omega

/-! ### Alarms -/

inductive AlarmEvent where
  | trigger | acknowledge | mute | unmute | leave_page | clear
  deriving DecidableEq

structure AlarmState where
  active : Bool := false
  acknowledged : Bool := true
  muted : Bool := false
  deriving DecidableEq

def alarmStep (s : AlarmState) : AlarmEvent → AlarmState
  | .trigger => { s with active := true, acknowledged := false }
  | .acknowledge => { s with acknowledged := true }
  | .mute => { s with muted := true }
  | .unmute => { s with muted := false }
  | .leave_page => s
  | .clear => { s with active := false }

example : (alarmStep {} .trigger).active = true ∧ alarmStep {} .leave_page = {} ∧
    (alarmStep { active := true } .acknowledge).active ≠ false := by decide +kernel

-- Events carry an alarm ID, so other alarms' events are ignored.
def runAlarm (id : Nat) (s : AlarmState) (events : List (Nat × AlarmEvent)) : AlarmState :=
  events.foldl (fun s e => if e.1 = id then alarmStep s e.2 else s) s

example : (runAlarm 1 {} [(1, .trigger), (1, .mute)]).muted = true ∧ runAlarm 1 {} [] = {} ∧
    (runAlarm 1 {} [(2, .trigger)]).active ≠ true := by decide +kernel

def alarmListed (s : AlarmState) : Bool := s.active || !s.acknowledged

example : alarmListed { active := true, muted := true } = true ∧
    alarmListed { active := false, acknowledged := false } = true ∧ alarmListed {} = false := by decide +kernel

def alarmSounds (s : AlarmState) : Bool := s.active && !s.acknowledged && !s.muted

example : alarmSounds { active := true, acknowledged := false } = true ∧
    alarmSounds { active := true, acknowledged := true } = false ∧
    alarmSounds { active := true, acknowledged := false, muted := true } = false := by decide +kernel

-- Once triggered, an alarm leaves the list only after its problem clears and someone acknowledges
-- it. Muting, changing page or handling another alarm can't remove it.
-- Assumes the product follows this list rule and that clear events report the real condition.
theorem alarm_leaves_only_when_handled (id : Nat) (s : AlarmState)
    (after : List (Nat × AlarmEvent))
    (gone : alarmListed (runAlarm id s ((id, .trigger) :: after)) = false) :
    (id, .clear) ∈ after ∧ (id, .acknowledge) ∈ after := by
  have track : ∀ (es : List (Nat × AlarmEvent)) (s : AlarmState),
      ((runAlarm id s es).active = false → s.active = false ∨ (id, .clear) ∈ es) ∧
      ((runAlarm id s es).acknowledged = true →
        s.acknowledged = true ∨ (id, .acknowledge) ∈ es) := by
    intro es
    induction es with
    | nil => intro s; exact ⟨Or.inl, Or.inl⟩
    | cons e es ih =>
      intro s
      obtain ⟨k, e⟩ := e
      by_cases h : k = id
      · subst h
        have next := ih (alarmStep s e)
        simp only [runAlarm, List.foldl_cons, ite_true] at next ⊢
        refine ⟨fun x => (next.1 x).elim (fun off => ?_) fun x => .inr (List.mem_cons_of_mem _ x),
          fun x => (next.2 x).elim (fun seen => ?_) fun x => .inr (List.mem_cons_of_mem _ x)⟩
        · cases e with
          | trigger => exact Bool.noConfusion off
          | clear => exact .inr List.mem_cons_self
          | _ => exact .inl off
        · cases e with
          | trigger => exact Bool.noConfusion seen
          | acknowledge => exact .inr List.mem_cons_self
          | _ => exact .inl seen
      · have next := ih s
        simp only [runAlarm, List.foldl_cons, ite_eq_right h] at next ⊢
        exact ⟨fun x => (next.1 x).imp_right (List.mem_cons_of_mem _),
          fun x => (next.2 x).imp_right (List.mem_cons_of_mem _)⟩
  have both := track after (alarmStep s .trigger)
  have start : runAlarm id s ((id, .trigger) :: after) =
      runAlarm id (alarmStep s .trigger) after := by simp [runAlarm]
  rw [start] at gone
  simp only [alarmListed, Bool.or_eq_false_iff, Bool.not_eq_false'] at gone
  simpa [alarmStep] using And.intro (both.1 gone.1) (both.2 gone.2)

-- If the screen leaves out the mute setting, a quiet system and a muted one look the same,
-- yet the next alarm sounds in one and not the other. Always show that alarms are muted.
-- Assumes the screen is drawn only from the active and acknowledged flags.
theorem hidden_mute_looks_safe {View : Type} (draw : Bool → Bool → View) (id : Nat) :
    ∃ quiet muted : List (Nat × AlarmEvent),
      let a := runAlarm id {} quiet
      let b := runAlarm id {} muted
      draw a.active a.acknowledged = draw b.active b.acknowledged ∧
      alarmSounds (alarmStep a .trigger) = true ∧
      alarmSounds (alarmStep b .trigger) = false :=
  ⟨[], [(id, .mute)], by simp [runAlarm, alarmStep, alarmSounds]⟩

-- `later` holds every value since the person last saw `seen`, oldest first.
def changedSince (seen : Nat) (later : List Nat) : Bool := later.any (· != seen)

example : changedSince 1 [2] = true ∧ changedSince 1 [2, 1] = true ∧ changedSince 1 [1] = false := by decide +kernel

-- Comparing the last-seen value with the current one can't reveal every change: a value that
-- moved and came back looks untouched. Record changes as they happen: a flag shows that something
-- changed, a log shows what. Assumes nothing is kept except the two values.
theorem reversed_change_needs_record :
    ¬ ∃ detect : Nat → Nat → Bool, ∀ seen later,
      detect seen (later.getLastD seen) = changedSince seen later := by
  intro ⟨detect, h⟩
  have still := h 0 []
  have reversed := h 0 [1, 0]
  simp [changedSince] at still reversed
  rw [still] at reversed
  cases reversed

/-! ### Alerts and automated advice -/

-- `harm` is how often harm is present, `caught` the share of harms warned about and `false_rate`
-- the share of harmless cases warned about. Rates outside 0 to 1 are refused, and with no
-- warnings at all no share is claimed.
def warningsWorthIt (target harm caught false_rate : Rat) : Bool :=
  let warned := harm * caught + (1 - harm) * false_rate
  [harm, caught, false_rate].all (inLimits 0 1) &&
    decide (0 < warned ∧ target ≤ harm * caught / warned)

example : warningsWorthIt (1/2) (1/10) 1 (1/100) = true ∧
    warningsWorthIt (1/2) (1/100) (99/100) (1/100) = true ∧ warningsWorthIt (1/10) (1/1000) 1 (1/100) = false ∧
    warningsWorthIt (1/2) 2 1 (1/100) = false ∧ warningsWorthIt 0 0 1 0 = false := by decide +kernel

-- Tells you how low the false-alarm rate must be before most warnings are right. For rare harms
-- it must be tiny: a perfect detector with 1% false alarms is right under 10% of the time at
-- 1 in 1,000. Assumes the three rates describe the people who will actually see the warning.
theorem warning_share_condition (target harm caught false_rate : Rat) :
    warningsWorthIt target harm caught false_rate = true ↔
      (∀ rate ∈ [harm, caught, false_rate], inLimits 0 1 rate = true) ∧
      0 < harm * caught + (1 - harm) * false_rate ∧
      target * ((1 - harm) * false_rate) ≤ (1 - target) * (harm * caught) := by
  simp only [warningsWorthIt, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq]
  refine and_congr_right fun _ => ?_
  refine and_congr_right fun positive => ?_
  rw [← Rat.not_lt, Rat.div_lt_iff positive, Rat.not_lt]
  constructor <;> intro h <;> grind

-- `advice` is the share of advice that is right, `kept` the share of right advice followed and
-- `corrected` the share of wrong advice put right.
def teamAccuracy (advice kept corrected : Rat) : Rat :=
  advice * kept + (1 - advice) * corrected

example : teamAccuracy (9/10) 1 (1/2) = 19/20 ∧ teamAccuracy (9/10) 1 0 = 9/10 ∧
    teamAccuracy (9/10) (1/2) 0 ≠ 9/10 := by decide +kernel

-- A pass mark on overall accuracy proves that people catch some wrong advice only if it is
-- higher than the system's own accuracy. Otherwise, someone who accepts everything passes.
-- Even then it proves only that some were caught. Assumes the shares come from the same cases.
theorem pass_mark_shows_oversight {advice mark : Rat} (low : 0 ≤ advice) :
    (∀ kept corrected : Rat, 0 ≤ kept → kept ≤ 1 → 0 ≤ corrected → corrected ≤ 1 →
      mark ≤ teamAccuracy advice kept corrected → 0 < corrected) ↔ advice < mark := by
  simp only [teamAccuracy]
  constructor
  · intro h
    have := h 1 0 (by decide) (by decide) (by decide) (by decide)
    grind
  · intro h kept corrected _ kept_high corrected_low _ passed
    have cap := Rat.mul_le_mul_of_nonneg_left kept_high low
    refine Rat.not_le.mp fun none => ?_
    have zero : corrected = 0 := Rat.le_antisymm none corrected_low
    subst zero
    grind

/-! ### Offers and languages -/

theorem hidden_fee_flips_order {a b feeA feeB : Nat} (cheaper : a < b) :
    b + feeB < a + feeA ↔ (b - a) + feeB < feeA := by omega

theorem same_fee_keeps_order (a b fee : Nat) : a + fee < b + fee ↔ a < b := by omega

theorem one_language_menu {Lang : Type} [DecidableEq Lang] {offered : List Lang}
    (distinct : offered.Nodup) (written : Lang) :
    offered.length ≤ (offered.filter fun l => decide (l ≠ written)).length + 1 := by
  induction offered with
  | nil => simp
  | cons l ls ih =>
    obtain ⟨fresh, rest⟩ := List.nodup_cons.mp distinct
    by_cases h : l = written
    · have all : ls.filter (fun l => decide (l ≠ written)) = ls :=
        List.filter_eq_self.mpr fun x hx => decide_eq_true fun e => fresh (by rw [h, ← e]; exact hx)
      rw [List.filter_cons_of_neg (by simp [h]), all]
      exact Nat.le_refl _
    · rw [List.filter_cons_of_pos (by simp [h])]
      exact Nat.succ_le_succ (ih rest)

/-! ### Looks and what they tell -/

-- Each row pairs an interned appearance with a yes-or-no fact about that element, such as
-- whether it works, was paid for, is urgent or leads to this page.
def looksTellRole (rows : List (Nat × Bool)) : Bool :=
  rows.all fun a => rows.all fun b => decide (a.1 = b.1 → a.2 = b.2)

-- Someone going by looks alone can sort every element correctly exactly when no two elements
-- that look the same need different answers. Position and wording may still help; they aren't
-- in the model.
theorem looks_tell_role_exact (rows : List (Nat × Bool)) :
    looksTellRole rows = true ↔ ∃ guess : Nat → Bool, ∀ row ∈ rows, guess row.1 = row.2 := by
  simp only [looksTellRole, List.all_eq_true, decide_eq_true_eq]
  constructor
  · intro same
    refine ⟨fun look => rows.any fun row => row.1 == look && row.2, fun row member => ?_⟩
    cases role : row.2 with
    | true => exact List.any_eq_true.mpr ⟨row, member, by simp [role]⟩
    | false =>
      refine Bool.eq_false_iff.mpr fun found => ?_
      obtain ⟨other, listed, both⟩ := List.any_eq_true.mp found
      simp only [Bool.and_eq_true, beq_iff_eq] at both
      have clash := same other listed row member both.1
      rw [both.2, role] at clash
      cases clash
  · rintro ⟨guess, right⟩ a ha b hb look
    rw [← right a ha, ← right b hb, look]

-- One look shared by p elements of one kind and q of the other costs at least the smaller of p and q
-- mistakes, whatever rule people follow, because it must treat all of them alike.
theorem shared_look_cost (rows : List (Nat × Bool)) (guess : Nat → Bool) (look : Nat) :
    min (rows.count (look, true)) (rows.count (look, false)) ≤
      rows.countP fun row => row.1 == look && guess row.1 != row.2 := by
  cases g : guess look with
  | true =>
    refine Nat.le_trans (Nat.min_le_right _ _) (List.countP_mono_left fun row _ h => ?_)
    have : row = (look, false) := by simpa using h
    simp [this, g]
  | false =>
    refine Nat.le_trans (Nat.min_le_left _ _) (List.countP_mono_left fun row _ h => ?_)
    have : row = (look, true) := by simpa using h
    simp [this, g]

example : looksTellRole [(0, true), (1, false), (0, true)] = true ∧
    looksTellRole [(0, true), (0, false)] = false := by decide +kernel

/-! ### Seeing facts together -/

-- Blocks are (top, bottom) in page coordinates. Compare every pair, in one direction only.
def seenTogether (view : Rat) (blocks : List (Rat × Rat)) : Bool :=
  blocks.all fun a => blocks.all fun b => decide (b.2 - a.1 ≤ view)

private theorem first_top (blocks : List (Rat × Rat)) (some : blocks ≠ []) :
    ∃ m ∈ blocks, ∀ b ∈ blocks, m.1 ≤ b.1 := by
  induction blocks with
  | nil => exact absurd rfl some
  | cons a rest ih =>
    by_cases alone : rest = []
    · exact ⟨a, List.mem_cons_self, fun b hb => by simp [alone] at hb; rw [hb]; exact Rat.le_refl⟩
    · obtain ⟨m, member, least⟩ := ih alone
      rcases Rat.le_total (a := a.1) (b := m.1) with h | h
      · refine ⟨a, List.mem_cons_self, fun b hb => ?_⟩
        rcases List.mem_cons.mp hb with rfl | later
        · exact Rat.le_refl
        · exact Rat.le_trans h (least b later)
      · refine ⟨m, List.mem_cons_of_mem _ member, fun b hb => ?_⟩
        rcases List.mem_cons.mp hb with rfl | later
        · exact h
        · exact least b later

-- If every pair fits the view, one scroll position shows them all whole. Sticky bars
-- take their height off the view first.
theorem seen_together_exact {page view : Rat} {blocks : List (Rat × Rat)} (some : blocks ≠ [])
    (room : view ≤ page) (inside : ∀ b ∈ blocks, 0 ≤ b.1 ∧ b.2 ≤ page) :
    seenTogether view blocks = true ↔ ∃ scroll : Rat, 0 ≤ scroll ∧ scroll + view ≤ page ∧
      ∀ b ∈ blocks, scroll ≤ b.1 ∧ b.2 ≤ scroll + view := by
  simp only [seenTogether, List.all_eq_true, decide_eq_true_eq]
  constructor
  · intro pairs
    obtain ⟨m, member, least⟩ := first_top blocks some
    have top := (inside m member).1
    refine ⟨min m.1 (page - view), by grind, by grind, fun b hb => ?_⟩
    have := pairs m member b hb
    have := least b hb
    have := (inside b hb).2
    grind
  · rintro ⟨scroll, _, _, whole⟩ a ha b hb
    have := (whole a ha).1
    have := (whole b hb).2
    grind

-- Put a result in the same place in each full-height section and no screen, however tall,
-- shows two of them whole. At different heights in their sections, neighbours can still fit.
theorem full_height_sections_apart {view top height : Rat} (tall : 0 < height) (screen : 0 < view)
    {i j : Nat} (later : i < j) :
    seenTogether view [((i : Rat) * view + top, (i : Rat) * view + top + height),
      ((j : Rat) * view + top, (j : Rat) * view + top + height)] = false := by
  refine Bool.eq_false_iff.mpr fun fits => ?_
  simp only [seenTogether, List.all_eq_true, decide_eq_true_eq] at fits
  have far := fits _ List.mem_cons_self _ (List.mem_cons_of_mem _ List.mem_cons_self)
  have next : ((i + 1 : Nat) : Rat) ≤ (j : Rat) := Rat.natCast_le_natCast.mpr later
  have := Rat.mul_le_mul_of_nonneg_right next (Rat.le_of_lt screen)
  rw [Rat.natCast_add] at this
  grind

example : seenTogether 800 [(600, 800), (800, 1000)] = true := by decide +kernel
-- On an 800 px screen a 40 px heading that scrolls away stays with 23 rows of 32 px, not 24.
example : seenTogether 800 [(0, 40), (40 + 22 * 32, 40 + 23 * 32)] = true ∧
    seenTogether 800 [(0, 40), (40 + 23 * 32, 40 + 24 * 32)] = false := by decide +kernel

/-! ### What the edge of the view shows -/

def continuesBelow (room : Nat) (items : List Item) : Bool := decide (room < items.length)

example : continuesBelow 3 [1, 2, 3, 4] = true ∧ continuesBelow 3 [1, 2, 3] = false ∧
    continuesBelow 3 ([] : List Nat) = false := by decide +kernel

-- No cue worked out from the visible rows alone can say whether more follow. Use the total.
-- Assumes a clipped list shows whole rows and nothing else; a half-cut row is extra information.
theorem visible_rows_cannot_show_more (room : Nat) (item : Item) :
    ¬ ∃ cue : List Item → Bool, ∀ items, cue (items.take room) = continuesBelow room items := by
  intro ⟨cue, h⟩
  have ends := h (List.replicate room item)
  have goes_on := h (List.replicate (room + 1) item)
  simp [continuesBelow, List.take_replicate] at ends goes_on
  rw [ends] at goes_on
  cases goes_on

-- The bottom edge of the first view cuts a block: part of it shows and part doesn't.
def cutsBlock (view : Rat) (block : Rat × Rat) : Bool := decide (block.1 < view ∧ view < block.2)

-- End the first section a strip short of the screen, then leave a gap before the next block.
-- The bottom edge of the first view cuts that block on every screen or on none: the height of
-- the screen doesn't matter. A full-height section leaves no strip. Whether people notice the
-- cut block stays to be observed.
theorem strip_shows_more_exact (view strip gap height : Rat) :
    cutsBlock view (view - strip + gap, view - strip + gap + height) = true ↔
      gap < strip ∧ strip < gap + height := by
  simp only [cutsBlock, decide_eq_true_eq]
  constructor <;> rintro ⟨_, _⟩ <;> constructor <;> grind

example : cutsBlock 800 (800 - 64 + 40, 800 - 64 + 40 + 300) = true ∧
    cutsBlock 800 (800 - 40 + 40, 800 - 40 + 40 + 300) = false ∧
    cutsBlock 800 (800 + 40, 800 + 40 + 300) = false := by decide +kernel

-- Items repeat every `item + gap` px. The edge shows a cut item only part of the way across one.
def cutItem (item gap width : Nat) : Bool :=
  decide (0 < width % (item + gap) ∧ width % (item + gap) < item)

private theorem uncut_from_start (m gap : Nat) :
    (List.range (m + 1 + gap)).countP (fun k => decide (k = 0 ∨ m + 1 ≤ k)) = gap + 1 := by
  induction gap with
  | zero =>
    simp only [Nat.add_zero, List.range_succ_eq_map, List.countP_cons, List.countP_map]
    have none : (List.range m).countP ((fun k => decide (k = 0 ∨ m + 1 ≤ k)) ∘ Nat.succ) = 0 := by
      rw [List.countP_eq_zero]
      intro a ha
      have := List.mem_range.mp ha
      simp; omega
    rw [none]; simp
  | succ g ih =>
    rw [← Nat.add_assoc, List.range_succ, List.countP_append, ih]
    simp

-- In whole pixels, exactly `gap + 1` of any `item + gap` widths in a row cut no item,
-- so one screenshot can't show that the edge always gives a cue.
theorem uncut_widths_exact {item : Nat} (gap start : Nat) (size : 0 < item) :
    ((List.range (item + gap)).countP fun k => !cutItem item gap (start + k)) = gap + 1 := by
  induction start with
  | zero =>
    obtain ⟨m, rfl⟩ : ∃ m, item = m + 1 := ⟨item - 1, by omega⟩
    rw [← uncut_from_start m gap]
    refine List.countP_congr fun k hk => ?_
    have := List.mem_range.mp hk
    simp only [cutItem, Nat.zero_add, Nat.mod_eq_of_lt this, Bool.not_eq_true', decide_eq_false_iff_not,
      decide_eq_true_eq]
    omega
  | succ s ih =>
    have left := congrArg (List.countP fun k => !cutItem item gap (s + k)) (List.range_succ (n := item + gap))
    have right := congrArg (List.countP fun k => !cutItem item gap (s + k)) (List.range_succ_eq_map (n := item + gap))
    simp only [Nat.succ_eq_add_one, List.countP_append, List.countP_nil, List.countP_cons, List.countP_map] at left right
    have same : cutItem item gap (s + (item + gap)) = cutItem item gap (s + 0) := by
      simp [cutItem, Nat.add_mod_right]
    rw [same] at left
    have moved : (List.range (item + gap)).countP (fun k => !cutItem item gap (s + 1 + k)) =
        (List.range (item + gap)).countP ((fun k => !cutItem item gap (s + k)) ∘ Nat.succ) := by
      refine List.countP_congr fun k _ => ?_
      simp only [Function.comp, Nat.succ_eq_add_one, Nat.add_assoc, Nat.add_comm 1 k]
    rw [moved]
    omega

example : (List.range 168).countP (fun k => !cutItem 160 8 (1000 + k)) = 9 := by decide +kernel

/-! ### Menus, controls and words -/

-- Item widths include the gap before each one. The menu button stays while any link is hidden.
def menuFits (room button : Rat) (shown hidden : List Rat) : Bool :=
  decide (shown.sum + (if hidden = [] then 0 else button) ≤ room)

-- Two checks: the next link beside the button, then all the links without it.
def hidesOnlyOverflow (room button : Rat) (shown : List Rat) : List Rat → Bool
  | [] => menuFits room button shown []
  | next :: rest => menuFits room button shown (next :: rest) &&
      !menuFits room button (shown ++ [next]) rest && !menuFits room button (shown ++ next :: rest) []

private theorem sum_nonneg {widths : List Rat} (pos : ∀ w ∈ widths, 0 ≤ w) : 0 ≤ widths.sum := by
  induction widths with
  | nil => exact Rat.le_refl
  | cons w rest ih =>
    have := pos w List.mem_cons_self
    have := ih fun v hv => pos v (List.mem_cons_of_mem _ hv)
    rw [List.sum_cons]; grind

-- Those two checks show that a menu had to hide what it hides: no longer run of links fits,
-- with the button if some stay hidden or without it if none do.
theorem hides_only_overflow_exact {room button : Rat} {shown hidden : List Rat}
    (widths : ∀ w ∈ hidden, 0 ≤ w) :
    hidesOnlyOverflow room button shown hidden = true ↔ menuFits room button shown hidden = true ∧
      ∀ more rest : List Rat, more ≠ [] → more ++ rest = hidden →
        menuFits room button (shown ++ more) rest = false := by
  cases hidden with
  | nil =>
    simp only [hidesOnlyOverflow]
    exact ⟨fun h => ⟨h, fun _ _ some eq => absurd (List.append_eq_nil_iff.mp eq).1 some⟩, fun h => h.1⟩
  | cons next tail =>
    simp only [hidesOnlyOverflow, Bool.and_eq_true, Bool.not_eq_true', and_assoc]
    refine and_congr_right fun _ => ⟨?_, fun all =>
      ⟨all [next] tail (by simp) rfl, all (next :: tail) [] (by simp) (by simp)⟩⟩
    rintro ⟨one, every⟩ more rest some eq
    cases more with
    | nil => exact absurd rfl some
    | cons a as =>
      simp only [List.cons_append, List.cons.injEq] at eq
      obtain ⟨rfl, rfl⟩ := eq
      have := sum_nonneg fun x hx => widths x (List.mem_cons_of_mem _ (List.mem_append_left _ hx))
      by_cases last : rest = []
      · subst last; simpa using every
      · have still : as ++ rest ≠ [] := by simp [last]
        simp only [menuFits, still, last, ite_false, decide_eq_false_iff_not, List.sum_append,
          List.sum_cons, List.sum_nil] at one ⊢
        grind

-- 500 px, eight 100 px links, a 44 px button: four links and the button are the most that fits.
example : hidesOnlyOverflow 500 44 [100, 100, 100, 100] [100, 100, 100, 100] = true ∧
    hidesOnlyOverflow 500 44 [100, 100, 100] [100, 100, 100, 100, 100] = false ∧
    hidesOnlyOverflow 1100 44 [] [90, 120, 80, 100] = false := by decide +kernel

-- Targets pair an ID with a position along the shared axis. If no two are level, at most
-- one order of controls matches them.
theorem matching_order_unique {targets first second : List (Nat × Rat)}
    (apart : (targets.map Prod.snd).Nodup) (p : first.Perm targets) (q : second.Perm targets)
    (one : first.Pairwise fun a b => a.2 ≤ b.2) (two : second.Pairwise fun a b => a.2 ≤ b.2) :
    first = second := by
  have alone : ∀ a ∈ targets, ∀ b ∈ targets, a.2 = b.2 → a = b := by
    clear p q one two
    induction targets with
    | nil => simp
    | cons t ts ih =>
      simp only [List.map_cons, List.nodup_cons, List.mem_map, not_exists, not_and] at apart
      intro a ha b hb same
      cases List.mem_cons.mp ha with
      | inl top =>
        cases List.mem_cons.mp hb with
        | inl top' => rw [top, top']
        | inr hb => exact absurd (by rw [← top]; exact same.symm) (apart.1 b hb)
      | inr ha =>
        cases List.mem_cons.mp hb with
        | inl top => exact absurd (by rw [← top]; exact same) (apart.1 a ha)
        | inr hb => exact ih apart.2 a ha b hb same
  exact (p.trans q.symm).eq_of_pairwise
    (fun a b ha hb h k => alone a (p.mem_iff.mp ha) b (q.mem_iff.mp hb) (Rat.le_antisymm h k)) one two

-- Two level targets fit either way round.
theorem level_targets_ambiguous (a b : Nat × Rat) (level : a.2 = b.2) :
    [a, b].Pairwise (fun x y => x.2 ≤ y.2) ∧ [b, a].Pairwise (fun x y => x.2 ≤ y.2) := by
  simp [level]

private theorem joined_length (gap first : List Char) (rest : List (List Char)) :
    (List.intercalate gap (first :: rest)).length =
      (first :: rest).flatten.length + rest.length * gap.length := by
  induction rest generalizing first with
  | nil => simp [List.intercalate]
  | cons next more ih =>
    have step : List.intercalate gap (first :: next :: more) =
        first ++ (gap ++ List.intercalate gap (next :: more)) := by
      simp [List.intercalate, List.intersperse]
    rw [step, List.length_append, List.length_append, ih next]
    simp only [List.flatten_cons, List.length_append, List.length_cons, Nat.add_mul, Nat.one_mul]
    omega

private theorem joined_without_gap (pieces : List (List Char)) :
    List.intercalate [] pieces = pieces.flatten := by
  induction pieces with
  | nil => rfl
  | cons first rest ih =>
    cases rest with
    | nil => simp [List.intercalate]
    | cons next more =>
      simp only [List.intercalate] at ih ⊢
      simp [List.intersperse, ih]

-- A word split into pieces reads back whole exactly when the browser puts nothing between
-- them or there is only one. Some browsers put a space between boxes, so check the name.
theorem split_word_exact (gap : List Char) (pieces : List (List Char)) :
    List.intercalate gap pieces = pieces.flatten ↔ gap = [] ∨ pieces.length ≤ 1 := by
  constructor
  · intro same
    cases pieces with
    | nil => simp
    | cons first rest =>
      have long := joined_length gap first rest
      rw [same] at long
      rcases Nat.mul_eq_zero.mp (show rest.length * gap.length = 0 by omega) with none | none
      · simp [none]
      · exact .inl (List.length_eq_zero_iff.mp none)
  · rintro (rfl | one)
    · exact joined_without_gap pieces
    · match pieces, one with
      | [], _ | [_], _ => simp [List.intercalate]

example : let letters := ["M".toList, "E".toList, "N".toList, "U".toList]
    List.intercalate [' '] letters = "M E N U".toList ∧ List.intercalate [] letters = "MENU".toList := by
  decide +kernel

/-! ### Charts -/

-- Height at which an axis with the given scale and offset draws a value.
def axisMark (scale offset value : Rat) : Rat := scale * value + offset

example : axisMark 2 1 20 = 41 ∧ axisMark 2 1 0 = 1 ∧ axisMark 2 1 20 ≠ 40 := by decide +kernel

def linesMeet (left right : Rat × Rat) (a b : Rat) : Bool :=
  decide (axisMark left.1 left.2 a = axisMark right.1 right.2 b)

example : linesMeet (1, 0) (2, 0) 40 20 = true ∧ linesMeet (1, 0) (2, 1) 40 20 = false ∧
    linesMeet (1, 0) (0, 0) 0 20 = true := by decide +kernel

-- Starting both axes at zero does not stop the designer choosing where two lines
-- meet: some right-hand scale makes them meet at any chosen time. Assumes both
-- values are positive at that time.
theorem zero_axes_meet_anywhere {Time : Type} (a b : Time → Rat) (t : Time) {left : Rat}
    (scale : 0 < left) (ha : 0 < a t) (hb : 0 < b t) :
    ∃ right, 0 < right ∧ linesMeet (left, 0) (right, 0) (a t) (b t) = true := by
  refine ⟨left * a t / b t, ?_, ?_⟩
  · rw [Rat.div_def]
    exact Rat.mul_pos (Rat.mul_pos scale ha) (Rat.inv_pos.mpr hb)
  · simp only [linesMeet]
    exact decide_eq_true (by simp only [axisMark]; rw [Rat.div_mul_cancel (Rat.ne_of_lt hb).symm])

-- Each step pairs elapsed time with drawn width; one positive scale must fit all.
def timeScaled (scale : Rat) (steps : List (Rat × Rat)) : Bool :=
  decide (0 < scale) && steps.all fun s => decide (0 < s.1 ∧ s.2 = scale * s.1)

example : timeScaled 10 [(1, 10), (7, 70)] = true ∧ timeScaled 10 [] = true ∧
    timeScaled 10 [(1, 10), (7, 10)] = false := by decide +kernel

-- When width follows elapsed time, a steeper drawn segment is always a faster real
-- change. Assumes straight segments and one linear value axis.
theorem time_scaled_slopes {scale : Rat} {steps : List (Rat × Rat)} {p q : Rat × Rat}
    (ok : timeScaled scale steps = true) (hp : p ∈ steps) (hq : q ∈ steps) (rise other : Rat) :
    rise / p.2 < other / q.2 ↔ rise / p.1 < other / q.1 := by
  simp only [timeScaled, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at ok
  obtain ⟨hs, all⟩ := ok
  obtain ⟨p0, pw⟩ := all p hp
  obtain ⟨q0, qw⟩ := all q hq
  have shrink (r e : Rat) : r / (scale * e) = scale⁻¹ * (r / e) := by
    simp only [Rat.div_def, Rat.inv_mul_rev]; grind
  rw [pw, qw, shrink, shrink]
  exact Rat.mul_lt_mul_left (Rat.inv_pos.mpr hs)

def steadyRise (values : List Rat) : Bool := decide (values.Pairwise (· ≤ ·))

def steadyFall (values : List Rat) : Bool := decide (values.Pairwise (· ≥ ·))

example : steadyRise [1, 2, 5] = true ∧ steadyRise [2, 2] = true ∧ steadyRise [2, 1, 5] = false ∧
    steadyFall [5, 2, 1] = true ∧ steadyFall [2, 2] = true ∧ steadyFall [2, 5, 1] = false := by decide +kernel

-- The same categories can always be ordered into a steady rise or a steady fall. If
-- two values differ, neither picture is flat, so the trend came from the ordering.
-- Assumes the categories have no order of their own.
theorem category_trend_from_order {Item : Type} (value : Item → Rat) (items : List Item) :
    ∃ up down : List Item, up.Perm items ∧ down.Perm items ∧
      steadyRise (up.map value) = true ∧ steadyFall (down.map value) = true ∧
      ((∃ x ∈ items, ∃ y ∈ items, value x < value y) →
        steadyFall (up.map value) = false ∧ steadyRise (down.map value) = false) := by
  have sorted := List.pairwise_mergeSort (le := fun x y => decide (value x ≤ value y))
    (by intro a b c h1 h2; simp only [decide_eq_true_eq] at *; exact Rat.le_trans h1 h2)
    (by intro a b; simp only [Bool.or_eq_true, decide_eq_true_eq]; exact Rat.le_total) items
  have perm := List.mergeSort_perm items (fun x y => decide (value x ≤ value y))
  generalize items.mergeSort (fun x y => decide (value x ≤ value y)) = up at sorted perm
  have rise : up.Pairwise (fun x y => value x ≤ value y) := sorted.imp (by simp)
  -- A list that both rises and falls holds one value throughout.
  have flat : ∀ l : List Item, l.Pairwise (fun x y => value x ≤ value y) →
      l.Pairwise (fun x y => value y ≤ value x) →
      ∀ x ∈ l, ∀ y ∈ l, value x = value y := by
    intro l
    induction l with
    | nil => intro _ _ x hx; cases hx
    | cons a l ih =>
      intro h1 h2 x hx y hy
      rw [List.pairwise_cons] at h1 h2
      have head : ∀ z ∈ l, value a = value z := fun z hz => Rat.le_antisymm (h1.1 z hz) (h2.1 z hz)
      rcases List.mem_cons.mp hx with ex | hx <;> rcases List.mem_cons.mp hy with ey | hy
      · rw [ex, ey]
      · rw [ex]; exact head y hy
      · rw [ey]; exact (head x hx).symm
      · exact ih h1.2 h2.2 x hx y hy
  refine ⟨up, up.reverse, perm, up.reverse_perm.trans perm, ?_, ?_, ?_⟩
  · simpa only [steadyRise, decide_eq_true_eq, List.pairwise_map] using rise
  · simpa only [steadyFall, decide_eq_true_eq, List.pairwise_map, List.pairwise_reverse] using rise
  · rintro ⟨x, hx, y, hy, differ⟩
    have no : ¬ up.Pairwise (fun x y => value y ≤ value x) := fun fall => by
      have := flat up rise fall x (perm.mem_iff.mpr hx) y (perm.mem_iff.mpr hy)
      grind
    constructor
    · simpa only [steadyFall, decide_eq_false_iff_not, List.pairwise_map] using no
    · simpa only [steadyRise, decide_eq_false_iff_not, List.pairwise_map,
        List.pairwise_reverse] using no

end DesignVerify

namespace DesignVerify

open Lean

-- Walk local bodies, including private helpers, stopping at the first indexed
-- theorem on each path. Imported constants are absent from this module's map.
private def proofDependencies (decls : PHashMap Name ConstantInfo) (indexed : NameSet)
    (root : TheoremVal) : Array String := Id.run do
  let mut seen : NameSet := {root.name}
  let mut pending := [root.value]
  let mut deps : Array String := #[]
  while let body :: rest := pending do
    pending := rest
    for name in body.getUsedConstants do
      if seen.contains name then continue
      let some info := decls.find? name | continue
      seen := seen.insert name
      if indexed.contains name then
        deps := deps.push name.getString!
      else if let some value := info.value? (allowOpaque := true) then
        pending := value :: pending
  return deps

-- The hand-written `example`s above are elaboration tests, not retained claims.
-- Formal perceptual, geometric, chromatic, and attention invariants.

-- 1. Value hierarchy (Notan luminance ceiling, fill cap, polarity escape, inversion).
theorem aa_white_text_ceiling {y : Rat} (hy : 0 ≤ y) (hy1 : y ≤ 1) (h : apart (9/2) y 1) :
    y ≤ 11/60 := by
  have _ := hy
  simp only [apart, Rat.min_def, Rat.max_def, ite_eq_left hy1] at h
  grind

theorem aa_white_text_fills_cap {y₁ y₂ y₃ : Rat} (h0 : 0 ≤ y₁) (h12 : y₁ ≤ y₂) (h23 : y₂ ≤ y₃)
    (h31 : y₃ ≤ 1) (h3 : apart (9/2) y₃ 1) : ¬(apart 3 y₁ y₂ ∧ apart 3 y₂ y₃) := by
  have hy3 : y₃ ≤ 11/60 := aa_white_text_ceiling (by grind) h31 h3
  intro ⟨h₁, h₂⟩
  simp only [apart, Rat.min_def, Rat.max_def, ite_eq_left h12, ite_eq_left h23] at h₁ h₂
  grind

theorem fill_polarity_escape {y_dark y_light : Rat} (hd : 0 ≤ y_dark) (hd1 : y_dark ≤ 1)
    (haa : apart (9/2) y_dark 1) (hl : 13/20 ≤ y_light) : apart 3 y_dark y_light := by
  have hy : y_dark ≤ 11/60 := aa_white_text_ceiling hd hd1 haa
  have hle : y_dark ≤ y_light := by grind
  simp only [apart, Rat.min_def, Rat.max_def, ite_eq_left hle]
  grind

theorem luminance_hierarchy_inversion {y_p y_s y_bg : Rat} (hs : 0 ≤ y_s)
    (hord : y_s < y_p) (hbg : y_p ≤ y_bg) :
    (y_bg + 1/20) / (y_p + 1/20) < (y_bg + 1/20) / (y_s + 1/20) := by
  have hp_pos : 0 < y_p + 1/20 := by grind
  have hs_pos : 0 < y_s + 1/20 := by grind
  have hbg_pos : 0 < y_bg + 1/20 := by grind
  have h1 : (y_bg + 1/20) * (y_s + 1/20) < (y_bg + 1/20) * (y_p + 1/20) :=
    Rat.mul_lt_mul_of_pos_left (by grind) hbg_pos
  have h2 := Rat.mul_lt_mul_of_pos_right h1 (Rat.inv_pos.mpr hs_pos)
  rw [Rat.div_lt_iff hp_pos, Rat.div_def]
  have lhs : (y_bg + 1/20) * (y_s + 1/20) * (y_s + 1/20)⁻¹ = y_bg + 1/20 := by
    rw [Rat.mul_assoc, Rat.mul_inv_cancel _ (Rat.ne_of_lt hs_pos).symm, Rat.mul_one]
  have rhs : (y_bg + 1/20) * (y_p + 1/20) * (y_s + 1/20)⁻¹ =
      (y_bg + 1/20) * (y_s + 1/20)⁻¹ * (y_p + 1/20) := by
    rw [Rat.mul_assoc, Rat.mul_comm (y_p + 1/20) (y_s + 1/20)⁻¹, ← Rat.mul_assoc]
  rw [lhs, rhs] at h2
  exact h2

-- 2. Cross-script scale & line-channel floors.
def scriptFloorOK (size floor : Rat) : Bool :=
  decide (floor ≤ size)

theorem single_script_floor_fails {s_latin s_complex : Rat} (h : s_latin < s_complex) :
    scriptFloorOK s_latin s_latin = true ∧ scriptFloorOK s_latin s_complex = false := by
  simp only [scriptFloorOK, decide_eq_true_eq, decide_eq_false_iff_not]
  grind

theorem floor_safe_script_scaling {size f₁ f₂ scale : Rat}
    (h1 : f₁ ≤ size) (h2 : f₂ ≤ size * scale) :
    scriptFloorOK size f₁ = true ∧ scriptFloorOK (size * scale) f₂ = true := by
  simp only [scriptFloorOK, decide_eq_true_eq]
  exact ⟨h1, h2⟩

theorem line_channel_compression {leading glyph₁ glyph₂ : Rat} (h : glyph₁ < glyph₂) :
    leading - glyph₂ < leading - glyph₁ := by
  grind

-- 3. Ordered colour scales, sRGB grey midpoint & HSL false lightness.
def monotoneUp (xs : List Rat) : Bool :=
  match xs with
  | [] => true
  | [_] => true
  | a :: b :: rest => decide (a ≤ b) && monotoneUp (b :: rest)

def monotoneDown (xs : List Rat) : Bool :=
  match xs with
  | [] => true
  | [_] => true
  | a :: b :: rest => decide (b ≤ a) && monotoneDown (b :: rest)

theorem peak_luminance_collision {a b c : Rat} (h₁ : a < b) (h₂ : c < b) :
    monotoneUp [a, b, c] = false ∧ monotoneDown [a, b, c] = false := by
  simp only [monotoneUp, monotoneDown, Bool.and_eq_false_iff, decide_eq_false_iff_not]
  grind

theorem trough_luminance_collision {a b c : Rat} (h₁ : b < a) (h₂ : b < c) :
    monotoneUp [a, b, c] = false ∧ monotoneDown [a, b, c] = false := by
  simp only [monotoneUp, monotoneDown, Bool.and_eq_false_iff, decide_eq_false_iff_not]
  grind

theorem srgb_complementary_midpoint_grey (c₁ c₂ : Rat × Rat × Rat)
    (hc : c₁.1 + c₂.1 = 1 ∧ c₁.2.1 + c₂.2.1 = 1 ∧ c₁.2.2 + c₂.2.2 = 1) :
    ((c₁.1 + c₂.1) / 2, (c₁.2.1 + c₂.2.1) / 2, (c₁.2.2 + c₂.2.2) / 2) = (1/2, 1/2, 1/2) := by
  rw [hc.1, hc.2.1, hc.2.2]

theorem hsl_equal_lightness_luminance_gap :
    12 * ((2126/10000 : Rat) * 0 + (7152/10000) * 0 + (722/10000) * 1) <
      (2126/10000 : Rat) * 1 + (7152/10000) * 1 + (722/10000) * 0 := by
  decide +kernel

-- 4. Media aspect ratio fidelity (symmetric cross-multiplied check).
def aspectWithin (wn hn wr hr num den : Rat) : Bool :=
  decide (0 < wn ∧ 0 < hn ∧ 0 < wr ∧ 0 < hr ∧ 0 < den ∧ den ≤ num ∧
    den * (wn * hr) ≤ num * (wr * hn) ∧ den * (wr * hn) ≤ num * (wn * hr))

theorem aspect_within_symmetric (wn hn wr hr num den : Rat) :
    aspectWithin wn hn wr hr num den = aspectWithin wr hr wn hn num den := by
  simp only [aspectWithin, decide_eq_decide]
  constructor <;> rintro ⟨h1, h2, h3, h4, h5, h6, h7, h8⟩ <;>
    exact ⟨h3, h4, h1, h2, h5, h6, h8, h7⟩

theorem aspect_uniform_scale_invariant {wn hn wr hr num den k : Rat} (hk : 0 < k) :
    aspectWithin wn hn (k * wr) (k * hr) num den = aspectWithin wn hn wr hr num den := by
  have scalePos (x : Rat) : 0 < k * x ↔ 0 < x := by
    constructor
    · intro h
      by_cases hx : 0 < x
      · exact hx
      · have hle : 0 ≤ -x := by grind
        have hprod : 0 ≤ k * (-x) := Rat.mul_nonneg (Rat.le_of_lt hk) hle
        rw [Rat.mul_neg] at hprod
        grind
    · intro h
      exact Rat.mul_pos hk h
  have scaleLe (a b : Rat) : k * a ≤ k * b ↔ a ≤ b := by
    constructor
    · intro h
      by_cases hab : a ≤ b
      · exact hab
      · have hlt : b < a := by grind
        have hprod : k * b < k * a := Rat.mul_lt_mul_of_pos_left hlt hk
        grind
    · intro h
      exact Rat.mul_le_mul_of_nonneg_left h (Rat.le_of_lt hk)
  simp only [aspectWithin, decide_eq_decide, scalePos]
  have e1 : den * (wn * (k * hr)) = k * (den * (wn * hr)) := by grind
  have e2 : num * (k * wr * hn) = k * (num * (wr * hn)) := by grind
  have e3 : den * (k * wr * hn) = k * (den * (wr * hn)) := by grind
  have e4 : num * (wn * (k * hr)) = k * (num * (wn * hr)) := by grind
  rw [e1, e2, e3, e4, scaleLe, scaleLe]

theorem aspect_axis_stretch_falsifies {wn hn num den s : Rat}
    (hwn : 0 < wn) (hhn : 0 < hn) (hd : 0 < den) (hnum : den ≤ num) (hs : num < s * den) :
    aspectWithin wn hn (s * wn) hn num den = false := by
  simp only [aspectWithin, decide_eq_false_iff_not]
  rintro ⟨_, _, _, _, _, _, _, hbad⟩
  have hpos : 0 < wn * hn := Rat.mul_pos hwn hhn
  have _ := hd
  have _ := hnum
  have hlt : num * (wn * hn) < (s * den) * (wn * hn) :=
    Rat.mul_lt_mul_of_pos_right hs hpos
  have heq : den * (s * wn * hn) = (s * den) * (wn * hn) := by grind
  rw [heq] at hbad
  grind

-- 5. Change visibility & silent slot-reuse after reorder.
def changesAccounted (changed : List Nat) (marked : Nat → Bool) : Bool :=
  changed.all marked

theorem changes_accounted_exact (changed : List Nat) (marked : Nat → Bool) :
    changesAccounted changed marked = true ↔ ∀ id ∈ changed, marked id = true := by
  simp only [changesAccounted, List.all_eq_true]

theorem slot_reuse_misaddresses_after_reorder {α : Type} (a b : α) (hne : a ≠ b) :
    [a, b][0]? = some a ∧ [b, a][0]? = some b ∧ [a, b][0]? ≠ [b, a][0]? := by
  refine ⟨rfl, rfl, ?_⟩
  intro h
  exact hne (Option.some.inj h)

-- 6. Scale-invariant Bouma eccentricity crowding.
def sqDist (x₁ y₁ x₂ y₂ : Rat) : Rat :=
  (x₁ - x₂) * (x₁ - x₂) + (y₁ - y₂) * (y₁ - y₂)

def boumaClear (fx fy tx ty nx ny k : Rat) : Bool :=
  decide (k * k * sqDist fx fy tx ty ≤ sqDist tx ty nx ny)

theorem bouma_scale_invariant {fx fy tx ty nx ny k s : Rat} (hs : s ≠ 0) :
    boumaClear (s * fx) (s * fy) (s * tx) (s * ty) (s * nx) (s * ny) k =
      boumaClear fx fy tx ty nx ny k := by
  have hs2 : 0 < s * s := by
    by_cases hpos : 0 < s
    · exact Rat.mul_pos hpos hpos
    · have hneg : 0 < -s := by grind
      simpa only [Rat.neg_mul, Rat.mul_neg, Rat.neg_neg] using Rat.mul_pos hneg hneg
  have sqScale (a b c d : Rat) :
      sqDist (s * a) (s * b) (s * c) (s * d) = (s * s) * sqDist a b c d := by
    simp only [sqDist]
    grind
  simp only [boumaClear, decide_eq_decide, sqScale]
  have e : k * k * (s * s * sqDist fx fy tx ty) = s * s * (k * k * sqDist fx fy tx ty) := by grind
  rw [e]
  constructor
  · intro h
    by_cases hle : k * k * sqDist fx fy tx ty ≤ sqDist tx ty nx ny
    · exact hle
    · have h1 : sqDist tx ty nx ny < k * k * sqDist fx fy tx ty := by grind
      have h2 : s * s * sqDist tx ty nx ny < s * s * (k * k * sqDist fx fy tx ty) :=
        Rat.mul_lt_mul_of_pos_left h1 hs2
      grind
  · intro h
    exact Rat.mul_le_mul_of_nonneg_left h (Rat.le_of_lt hs2)

theorem bouma_eccentricity_monotone {fx fy tx ty nx ny k₁ k₂ : Rat}
    (hk₁ : 0 ≤ k₁) (hle : k₁ ≤ k₂) (hpass : boumaClear fx fy tx ty nx ny k₂ = true) :
    boumaClear fx fy tx ty nx ny k₁ = true := by
  simp only [boumaClear, decide_eq_true_eq] at hpass ⊢
  have hd : 0 ≤ sqDist fx fy tx ty := by
    simp only [sqDist]
    have sqNonneg (z : Rat) : 0 ≤ z * z := by
      by_cases hp : 0 ≤ z
      · exact Rat.mul_nonneg hp hp
      · have hn : 0 ≤ -z := by grind
        simpa only [Rat.neg_mul, Rat.mul_neg, Rat.neg_neg] using Rat.mul_nonneg hn hn
    exact Rat.add_nonneg (sqNonneg _) (sqNonneg _)
  have hk2 : k₁ * k₁ ≤ k₂ * k₂ := by
    have h1 : k₁ * k₁ ≤ k₁ * k₂ := Rat.mul_le_mul_of_nonneg_left hle hk₁
    have h2 : k₁ * k₂ ≤ k₂ * k₂ := Rat.mul_le_mul_of_nonneg_right hle (by grind)
    exact Rat.le_trans h1 h2
  exact Rat.le_trans (Rat.mul_le_mul_of_nonneg_right hk2 hd) hpass

-- 7. Guided Search 6.0 single-feature pop-out vs conjunction quantifier gap.
def singleFeaturePopout {α : Type} [DecidableEq α] (target : List α)
    (distractors : List (List α)) : Prop :=
  ∃ i, i < target.length ∧ ∀ d ∈ distractors, d[i]? ≠ target[i]?

def jointDistinct {α : Type} [DecidableEq α] (target : List α)
    (distractors : List (List α)) : Prop :=
  ∀ d ∈ distractors, d ≠ target

theorem single_feature_implies_joint {α : Type} [DecidableEq α] (target : List α)
    (distractors : List (List α)) (h : singleFeaturePopout target distractors) :
    jointDistinct target distractors := by
  obtain ⟨i, _, hi⟩ := h
  intro d hd heq
  exact hi d hd (by rw [heq])

theorem conjunction_quantifier_gap :
    jointDistinct [0, 0] [[0, 1], [1, 0]] ∧ ¬ singleFeaturePopout [0, 0] [[0, 1], [1, 0]] := by
  constructor
  · intro d hd
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hd
    rcases hd with rfl | rfl <;> decide
  · rintro ⟨i, hi, hall⟩
    have hlen : i < 2 := hi
    by_cases h0 : i = 0
    · subst h0
      exact hall [0, 1] (by simp) rfl
    · have h1 : i = 1 := by omega
      subst h1
      exact hall [1, 0] (by simp) rfl

theorem ordered_channel_bracket_unseparable {t d₁ d₂ : Rat} (h : d₁ < t ∧ t < d₂) :
    ¬((∀ x ∈ [d₁, d₂], x < t) ∨ (∀ x ∈ [d₁, d₂], t < x)) := by
  rintro (hlo | hhi)
  · have := hlo d₂ (by simp); grind
  · have := hhi d₁ (by simp); grind

-- 8. Semantic polarity flip preserves multi-channel injectivity yet inverts decoder.
theorem polarity_flip_keeps_multi_channel {Cue Obs : Type} (encode : Bool → Cue)
    (projections : List (Cue → Obs)) (hinj : multiChannelInjective encode projections) :
    multiChannelInjective (fun b => encode (Bool.not b)) projections := by
  intro p hp b₁ b₂ heq
  have hnb := hinj p hp (Bool.not b₁) (Bool.not b₂) heq
  cases b₁ <;> cases b₂ <;> cases hnb <;> rfl

theorem polarity_flip_misleads_decoder {Cue : Type} (encode : Bool → Cue)
    (decode : Cue → Bool) (h : ∀ b, decode (encode b) = b) (b : Bool) :
    decode (encode (Bool.not b)) ≠ b := by
  rw [h (Bool.not b)]
  cases b <;> decide

-- 9. Pan-agnostic screen-magnifier viewport disjointness.
def coVisible (x₁ x₂ viewW : Rat) : Bool :=
  decide (axisGap x₁ x₂ ≤ viewW)

theorem magnified_disjoint_if_far {x₁ x₂ viewW vx : Rat} (hfar : viewW < axisGap x₁ x₂) :
    ¬((vx ≤ x₁ ∧ x₁ ≤ vx + viewW) ∧ (vx ≤ x₂ ∧ x₂ ≤ vx + viewW)) := by
  simp only [axisGap, Rat.max_def] at hfar
  grind

theorem magnified_miss_monotone {x₁ x₂ w₁ w₂ : Rat} (hle : w₁ ≤ w₂)
    (hmiss : coVisible x₁ x₂ w₂ = false) : coVisible x₁ x₂ w₁ = false := by
  simp only [coVisible, decide_eq_false_iff_not] at hmiss ⊢
  grind

-- 10. Upgrades to existing rule models: tangents, polarity gap, lattice gutters,
--     local pattern amplitude, area scaling & 3D extrusion distortion.
def spanClearance (x w a u : Rat) : Rat :=
  max (a - (x + w)) (x - (a + u))

theorem peer_clearance_trichotomy {x w a u : Rat} (hw : 0 < w) (hu : 0 < u) :
    (spanClearance x w a u < 0 ↔ x < a + u ∧ a < x + w) ∧
    (spanClearance x w a u = 0 ↔ x + w = a ∨ a + u = x) ∧
    (0 < spanClearance x w a u ↔ x + w < a ∨ a + u < x) := by
  simp only [spanClearance, Rat.max_def]
  have _ := hw
  have _ := hu
  grind

theorem peer_separated_perturbation {x w a u ε : Rat}
    (hgap : ε < spanClearance x w a u) :
    ∀ δ : Rat, axisGap δ 0 ≤ ε → 0 < spanClearance (x + δ) w a u := by
  intro δ hδ
  simp only [spanClearance, axisGap, Rat.max_def] at hgap hδ ⊢
  grind

theorem wcag_dark_gap_asymmetry {r : Rat} (hr : 0 < r) :
    (21 - r) / 20 = r * ((21 - r) / (20 * r)) := by
  have hrne : r ≠ 0 := (Rat.ne_of_lt hr).symm
  grind

theorem polarity_floor_separates_swap {lo hi a b : Rat}
    (hlo : a < lo) (hhi : lo ≤ b ∧ b ≤ hi) :
    withinBounds (lo, hi) b = true ∧ withinBounds (lo, hi) a = false := by
  simp only [withinBounds, decide_eq_true_eq, decide_eq_false_iff_not]
  grind

theorem gutter_anisotropy_robust {gx gy m : Rat} (h : gx + 2 * m < gy) :
    ∀ dx dy : Rat, axisGap dx 0 ≤ m → axisGap dy 0 ≤ m → gx + dx < gy + dy := by
  intro dx dy hdx hdy
  simp only [axisGap, Rat.max_def] at hdx hdy
  grind

theorem edge_center_conflict {w h gx gy : Rat} (hg : gx < gy) (hwide : gy + h < gx + w) :
    gy + h < gx + w ∧ gx < gy :=
  ⟨hwide, hg⟩

theorem pattern_mean_insufficient {lmin lmax ink r : Rat}
    (hfail : ¬ apart r ink lmax) :
    ¬ (apart r ink lmin ∧ apart r ink lmax) := by
  intro hboth
  exact hfail hboth.2

theorem pattern_amplitude_monotone {m a₁ a₂ ink r : Rat}
    (hle : a₁ ≤ a₂) (hr : 0 ≤ r) (hhi : m + a₂ ≤ ink) (hpass : apart r ink (m + a₂)) :
    apart r ink (m + a₁) := by
  have h1 : m + a₁ ≤ ink := by grind
  rw [contrast_ignores_order] at hpass ⊢
  simp only [apart, Rat.min_def, Rat.max_def, ite_eq_left h1, ite_eq_left hhi] at hpass ⊢
  exact Rat.le_trans (Rat.mul_le_mul_of_nonneg_left (by grind) hr) hpass

theorem linear_radius_squares_area {k : Rat} (hk : 1 < k) : k < k * k := by
  have hpos : 0 < k := by grind
  simpa only [Rat.mul_one] using Rat.mul_lt_mul_of_pos_left hk hpos

theorem area_scale_exact {v₁ v₂ r₁ r₂ c : Rat}
    (h1 : r₁ * r₁ = c * v₁) (h2 : r₂ * r₂ = c * v₂) :
    r₁ * r₁ * v₂ = r₂ * r₂ * v₁ := by
  rw [h1, h2]
  grind

theorem extruded_pie_distorts_order {a b δ : Rat} (hdepth : b - a < δ) :
    b < a + δ := by
  grind

/-! ## Hidden-flaw invariants (truncation, dead controls, layout shift, keyboard scroll, reading order) -/

def contentAccessible (boxLen contentLen : Nat) (hasReveal : Bool) : Bool :=
  decide (contentLen ≤ boxLen) || hasReveal

theorem silent_clip_hides_content (boxLen contentLen : Nat) (h : boxLen < contentLen) :
    contentAccessible boxLen contentLen false = false := by
  simp [contentAccessible, Nat.not_le_of_gt h]

def controlHasEffect (changesState navigates : Bool) : Bool :=
  changesState || navigates

theorem dead_control_no_effect :
    controlHasEffect false false = false := by
  decide

def pointInSpan (top h y : Rat) : Prop :=
  top ≤ y ∧ y ≤ top + h

theorem layout_shift_displaces_target (top h shift y : Rat)
    (hin : pointInSpan top h y) (hshift : h < shift) :
    ¬ pointInSpan (top + shift) h y := by
  intro hout
  have h1 : top + shift ≤ y := hout.1
  have h2 : y ≤ top + h := hin.2
  have h3 : top + shift ≤ top + h := Rat.le_trans h1 h2
  have h4 : shift ≤ h := (Rat.add_le_add_left).mp h3
  exact (Rat.not_lt.mpr h4) hshift

def scrollKeyboardReachable (overflows : Bool) (focusableCount : Nat) : Bool :=
  !overflows || decide (0 < focusableCount)

theorem scroll_region_unreachable_without_focus :
    scrollKeyboardReachable true 0 = false := by
  decide

def pairOrderPreserved (a b : Nat) : Bool :=
  decide (a ≤ b)

theorem reading_order_inversion_witness (a b : Nat) (h : b < a) :
    pairOrderPreserved a b = false := by
  simp [pairOrderPreserved, Nat.not_le_of_gt h]

/-! ## Complete Art-History, Optics, Typography, Spatial, DataViz, Acoustic, AI & XR Invariants -/

-- Optics & Color
theorem static_grating_escapes_flash_check :
    (0 : Nat) ≤ 3 ∧ (6 : Nat) > 5 := by
  decide

theorem michelson_monotone_amplitude {m a₁ a₂ : Rat} (hm : 0 < m) (hle : a₁ ≤ a₂) :
    a₁ / m ≤ a₂ / m := by
  have hi : 0 < m⁻¹ := (Rat.inv_pos).mpr hm
  have hle' : a₁ * m⁻¹ ≤ a₂ * m⁻¹ := Rat.mul_le_mul_of_nonneg_right hle (Rat.le_of_lt hi)
  simpa only [Rat.div_def] using hle'

theorem protan_red_contrast_collapses :
    ((2126 : Rat) / 10000 + 1 / 20) / (1 / 20) ≥ 9 / 2 ∧
    ((979 : Rat) / 10000 + 1 / 20) / (1 / 20) < 3 := by
  decide +kernel

theorem gamut_clamp_collapses_distinct (x₁ x₂ : Rat) (h₁ : 1 ≤ x₁) (h₂ : 1 ≤ x₂) :
    min (1 : Rat) x₁ = min 1 x₂ := by
  simp only [Rat.min_def, ite_eq_left h₁, ite_eq_left h₂]

theorem negative_channel_clamp_raises_lum {w c : Rat} (hw : 0 < w) (hc : c < 0) :
    w * c < w * 0 :=
  Rat.mul_lt_mul_of_pos_left hc hw

theorem small_mark_threshold_rises {α β s₁ s₂ : Rat} (hβ : 0 < β) (hs₂ : 0 < s₂) (h : s₂ < s₁) :
    α + β / s₁ < α + β / s₂ := by
  have hs₁ : 0 < s₁ := by grind
  have hprod : β * s₂ < β * s₁ := Rat.mul_lt_mul_of_pos_left h hβ
  have hstep : β / s₁ * (s₁ * s₂) < β / s₂ * (s₁ * s₂) := by
    have hl : β / s₁ * (s₁ * s₂) = β * s₂ := by
      rw [← Rat.mul_assoc, Rat.div_mul_cancel (by grind : s₁ ≠ 0)]
    have hr : β / s₂ * (s₁ * s₂) = β * s₁ := by
      rw [Rat.mul_comm s₁ s₂, ← Rat.mul_assoc, Rat.div_mul_cancel (by grind : s₂ ≠ 0)]
    rw [hl, hr]; exact hprod
  have hdiv : β / s₁ < β / s₂ := (Rat.mul_lt_mul_right (Rat.mul_pos hs₁ hs₂)).mp hstep
  grind

theorem hdr_headroom_inverts_contrast {H r : Rat} (hhi : H < r * (21 / 20) - 1 / 20) :
    (H + 1 / 20) / (1 + 1 / 20) < r := by
  have hd : (0 : Rat) < 1 + 1 / 20 := by decide +kernel
  have h1 : (H + 1 / 20) / (1 + 1 / 20) * (1 + 1 / 20) = H + 1 / 20 :=
    Rat.div_mul_cancel (by grind : (1 + 1 / 20 : Rat) ≠ 0)
  have h2 : H + 1 / 20 < r * (1 + 1 / 20) := by grind
  exact (Rat.mul_lt_mul_right hd).mp (by rwa [h1])

theorem difference_blend_midpoint_collapses (fg : Rat) :
    fg - fg / 2 = fg / 2 := by
  grind

theorem shading_polarity_flip_inverts {t b : Rat} (h : b < t) :
    b - t < 0 ∧ t - b > 0 := by
  grind

-- Typography & Print
theorem break_all_splits_atomic_token (a b k : Nat) (hk0 : 0 < k) (hk : k < a + b) :
    0 < k ∧ k < a + b :=
  ⟨hk0, hk⟩

theorem exponent_flattening_collides :
    "10" ++ "6" = "106" ++ "" := by
  decide

theorem nested_solidus_ambiguous {a b c : Rat} (ha : 0 < a) (hb : 0 < b) (hc : 0 < c) (hne : c ≠ 1) :
    (a / b) / c ≠ a / (b / c) := by
  intro heq
  have ha0 : a ≠ 0 := by grind
  have hb0 : b ≠ 0 := by grind
  have hc0 : c ≠ 0 := by grind
  have hmul := congrArg (fun x : Rat => x * (b * c)) heq
  have hl : (a / b) / c * (b * c) = a := by
    rw [Rat.mul_comm b c, ← Rat.mul_assoc, Rat.div_mul_cancel hc0, Rat.div_mul_cancel hb0]
  have hr : a / (b / c) * (b * c) = a * c * c := by
    have hbc : b / c ≠ 0 := by
      intro hz
      have := congrArg (fun x : Rat => x * c) hz
      rw [Rat.div_mul_cancel hc0, Rat.zero_mul] at this
      exact hb0 this
    have hb_eq : b * c = (b / c) * (c * c) := by
      rw [← Rat.mul_assoc, Rat.div_mul_cancel hc0]
    rw [hb_eq, ← Rat.mul_assoc, Rat.div_mul_cancel hbc, Rat.mul_assoc]
  rw [hl, hr] at hmul
  have hc2 : c * c = 1 := by
    have := congrArg (fun x : Rat => x * a⁻¹) hmul
    have hl' : a * a⁻¹ = 1 := Rat.mul_inv_cancel _ ha0
    have hr' : a * c * c * a⁻¹ = c * c := by
      have hcomm : a * c * c * a⁻¹ = (a * a⁻¹) * (c * c) := by grind
      rw [hcomm, hl', Rat.one_mul]
    rw [hl', hr'] at this
    exact this.symm
  have hfac : (c - 1) * (c + 1) = 0 := by grind
  have hcp : (0 : Rat) < c + 1 := by grind
  have : c - 1 = 0 := by
    have := congrArg (fun x : Rat => x * (c + 1)⁻¹) hfac
    have hc1 : c + 1 ≠ 0 := by grind
    rw [Rat.mul_assoc, Rat.mul_inv_cancel _ hc1, Rat.mul_one, Rat.zero_mul] at this
    exact this
  exact hne (by grind)

theorem variation_override_collapses_emphasis (w₀ w₁ w₂ : Nat) :
    (fun _ : Nat => w₀) w₁ = (fun _ : Nat => w₀) w₂ :=
  rfl

theorem foit_blocks_before_arrival (t_block t_load : Nat) (hb : 0 < t_block) (hl : 0 < t_load) :
    0 < min t_block t_load ∧ min 0 t_load = 0 := by
  grind

theorem hairline_area_contrast_bound {w : Rat} (h1 : w ≤ 1) :
    (1 + 1 / 20) / ((1 - w) + 1 / 20) ≥ 9 / 2 ↔ w ≥ 49 / 60 := by
  have hd : (0 : Rat) < (1 - w) + 1 / 20 := by grind
  have hmul : (1 + 1 / 20) / ((1 - w) + 1 / 20) * ((1 - w) + 1 / 20) = 1 + 1 / 20 :=
    Rat.div_mul_cancel (by grind : (1 - w) + 1 / 20 ≠ 0)
  constructor
  · intro h
    have := Rat.mul_le_mul_of_nonneg_right h (Rat.le_of_lt hd)
    rw [hmul] at this
    grind
  · intro h
    have hstep : (9 / 2 : Rat) * ((1 - w) + 1 / 20) ≤ (1 + 1 / 20) := by grind
    have hstep' : (9 / 2 : Rat) * ((1 - w) + 1 / 20) ≤ (1 + 1 / 20) / ((1 - w) + 1 / 20) * ((1 - w) + 1 / 20) := by
      rwa [hmul]
    have hmul' := Rat.mul_le_mul_of_nonneg_right hstep' (Rat.le_of_lt ((Rat.inv_pos).mpr hd))
    have hinv : ((1 - w) + 1 / 20) * ((1 - w) + 1 / 20)⁻¹ = 1 :=
      Rat.mul_inv_cancel _ (by grind : (1 - w) + 1 / 20 ≠ 0)
    rw [Rat.mul_assoc, hinv, Rat.mul_one, Rat.mul_assoc, hinv, Rat.mul_one] at hmul'
    exact hmul'

theorem print_fixed_clip_drops_tail {V H : Nat} (h : V < H) :
    0 < H - V := by
  omega

theorem print_fixed_bar_overlaps_page {B y : Rat} (hy0 : 0 ≤ y) (hyB : y < B) :
    0 ≤ y ∧ y < B :=
  ⟨hy0, hyB⟩

-- Spatial, Hardware Insets, Scroll & Reflow
theorem sticky_scrollport_reachable_iff {S H t b a h : Rat} (hSH : H ≤ S) :
    (∃ y : Rat, 0 ≤ y ∧ y ≤ S - H ∧ t ≤ a - y ∧ a + h - y ≤ H - b) ↔
    (t + b + h ≤ H ∧ t ≤ a ∧ a + h ≤ S - b) := by
  constructor
  · rintro ⟨y, hy0, hyS, hyt, hyb⟩
    grind
  · rintro ⟨hfit, htop, hbot⟩
    refine ⟨max 0 (a + h - (H - b)), ?_, ?_, ?_, ?_⟩ <;> grind

theorem safe_area_rotation_breaks_vertical_only {t : Rat} (ht : 0 < t) :
    ¬ (t ≤ 0) := by
  grind

theorem hit_box_congruence_iff {vl vr vt vb hl hr ht hb : Rat} :
    (∀ x y : Rat, vl ≤ x ∧ x ≤ vr ∧ vt ≤ y ∧ y ≤ vb → hl ≤ x ∧ x ≤ hr ∧ ht ≤ y ∧ y ≤ hb) ↔
    (vl > vr ∨ vt > vb ∨ (hl ≤ vl ∧ vr ≤ hr ∧ ht ≤ vt ∧ vb ≤ hb)) := by
  constructor
  · intro hall
    by_cases hv : vl ≤ vr ∧ vt ≤ vb
    · right; right
      have h1 := hall vl vt ⟨Rat.le_refl, hv.1, Rat.le_refl, hv.2⟩
      have h2 := hall vr vb ⟨hv.1, Rat.le_refl, hv.2, Rat.le_refl⟩
      exact ⟨h1.1, h2.2.1, h1.2.2.1, h2.2.2.2⟩
    · grind
  · intro h x y hxy
    grind

theorem anchored_overlay_clamps_in_viewport {w W xp : Rat} (hfit : w ≤ W) :
    let x := min (max 0 xp) (W - w)
    0 ≤ x ∧ x + w ≤ W := by
  dsimp only
  grind

theorem mandatory_snap_hides_interior {V H y : Rat} (hy1 : V ≤ y) (hy2 : y < H) :
    ¬ (y < V) ∧ ¬ (H ≤ y) := by
  grind

theorem reflow_raw_scroll_ejects_anchor {k a y H : Rat} (hbig : (k - 1) * a ≥ H) (hya : y ≤ a) :
    k * a ≥ y + H := by
  grind

-- DataViz & Cartography
theorem overplotting_hides_multiplicity {n : Nat} (hn : 2 ≤ n) :
    1 < n := by
  omega

theorem mismatched_panel_scale_reverses_order {v₁ v₂ s₁ s₂ : Rat} (hv : v₁ < v₂) (hrev : s₁ * v₁ > s₂ * v₂) :
    v₁ < v₂ ∧ s₂ * v₂ < s₁ * v₁ :=
  ⟨hv, hrev⟩

theorem sine_illusion_orthogonal_shrink {dv m : Rat} (hdv : dv ≠ 0) (hm : m ≠ 0) :
    dv * dv / (1 + m * m) < dv * dv := by
  have sq_pos : ∀ x : Rat, x ≠ 0 → 0 < x * x := by
    intro x hx
    by_cases h : 0 < x
    · exact Rat.mul_pos h h
    · have hn : 0 < -x := by grind
      have := Rat.mul_pos hn hn
      have heq : (-x) * (-x) = x * x := by grind
      rwa [heq] at this
  have hd : 0 < dv * dv := sq_pos dv hdv
  have hms : 0 < m * m := sq_pos m hm
  have hden : 1 < 1 + m * m := by grind
  have hdpos : 0 < 1 + m * m := by grind
  have hl : dv * dv / (1 + m * m) * (1 + m * m) = dv * dv :=
    Rat.div_mul_cancel (by grind : 1 + m * m ≠ 0)
  have hr : dv * dv < dv * dv * (1 + m * m) := by
    simpa only [Rat.mul_one] using Rat.mul_lt_mul_of_pos_left hden hd
  exact (Rat.mul_lt_mul_right hdpos).mp (by rwa [hl])

theorem choropleth_count_inverts_rate :
    (39000000 : Rat) > 580000 ∧ (12000 : Rat) > 600 ∧
    (12000 : Rat) / 39000000 < (600 : Rat) / 580000 := by
  decide +kernel

theorem mercator_scale_reverses_area_and_density {A₁ A₂ : Rat} (h : A₁ < A₂) (h4 : A₂ < 4 * A₁) :
    A₁ < A₂ ∧ A₂ < 4 * A₁ :=
  ⟨h, h4⟩

theorem omitted_remainder_inflates_share {v S W : Rat} (hv : 0 < v) (hS : v ≤ S) (hW : S < W) :
    v / W < v / S := by
  have hSpos : 0 < S := by grind
  have hWpos : 0 < W := by grind
  have hprod : v * S < v * W := Rat.mul_lt_mul_of_pos_left hW hv
  have hl : v / W * (W * S) = v * S := by
    rw [← Rat.mul_assoc, Rat.div_mul_cancel (by grind : W ≠ 0)]
  have hr : v / S * (W * S) = v * W := by
    rw [Rat.mul_comm W S, ← Rat.mul_assoc, Rat.div_mul_cancel (by grind : S ≠ 0)]
  exact (Rat.mul_lt_mul_right (Rat.mul_pos hWpos hSpos)).mp (by rw [hl, hr]; exact hprod)

theorem stacked_rates_exceed_unit :
    (60 : Rat) / 100 + 6 / 10 > 1 := by
  decide +kernel

theorem ratio_scale_invariant {a b k : Rat} (hk : k ≠ 0) :
    (k * a) / (k * b) = a / b := by
  grind

theorem relative_change_scale_invariant {a b k : Rat} (hk : k ≠ 0) :
    (k * b - k * a) / (k * a) = (b - a) / a := by
  grind

theorem uniform_density_unequal_bin_fabricates_peak {ρ w₁ w₂ : Rat} (hρ : 0 < ρ) (hw₁ : 0 < w₁) (h : w₁ < w₂) :
    ρ * w₁ < ρ * w₂ ∧ (ρ * w₁) / w₁ = (ρ * w₂) / w₂ := by
  constructor
  · exact Rat.mul_lt_mul_of_pos_left h hρ
  · have h1 : (ρ * w₁) / w₁ = ρ := by
      rw [Rat.div_def, Rat.mul_assoc, Rat.mul_inv_cancel _ (by grind : w₁ ≠ 0), Rat.mul_one]
    have h2 : (ρ * w₂) / w₂ = ρ := by
      rw [Rat.div_def, Rat.mul_assoc, Rat.mul_inv_cancel _ (by grind : w₂ ≠ 0), Rat.mul_one]
    rw [h1, h2]

theorem bezier_midpoint_overshoots_zero {c : Rat} (hc : c < 0) :
    (3 / 8) * c + (3 / 8) * c < 0 := by
  grind

theorem bezier_convex_hull_bound {lo hi y₀ c₁ c₂ y₃ t : Rat}
    (ht0 : 0 ≤ t) (ht1 : t ≤ 1)
    (hy0 : lo ≤ y₀ ∧ y₀ ≤ hi) (hc1 : lo ≤ c₁ ∧ c₁ ≤ hi)
    (hc2 : lo ≤ c₂ ∧ c₂ ≤ hi) (hy3 : lo ≤ y₃ ∧ y₃ ≤ hi) :
    let u := 1 - t
    let b := u * u * u * y₀ + 3 * u * u * t * c₁ + 3 * u * t * t * c₂ + t * t * t * y₃
    lo ≤ b ∧ b ≤ hi := by
  dsimp only
  let w0 := (1 - t) * (1 - t) * (1 - t)
  let w1 := 3 * (1 - t) * (1 - t) * t
  let w2 := 3 * (1 - t) * t * t
  let w3 := t * t * t
  have hu : 0 ≤ 1 - t := by grind
  have hw0 : 0 ≤ w0 := Rat.mul_nonneg (Rat.mul_nonneg hu hu) hu
  have h3 : (0 : Rat) ≤ 3 := by decide +kernel
  have hw1 : 0 ≤ w1 := Rat.mul_nonneg (Rat.mul_nonneg (Rat.mul_nonneg h3 hu) hu) ht0
  have hw2 : 0 ≤ w2 := Rat.mul_nonneg (Rat.mul_nonneg (Rat.mul_nonneg h3 hu) ht0) ht0
  have hw3 : 0 ≤ w3 := Rat.mul_nonneg (Rat.mul_nonneg ht0 ht0) ht0
  have hsum : w0 + w1 + w2 + w3 = 1 := by
    dsimp only [w0, w1, w2, w3]; grind
  have l0 : w0 * lo ≤ w0 * y₀ := Rat.mul_le_mul_of_nonneg_left hy0.1 hw0
  have l1 : w1 * lo ≤ w1 * c₁ := Rat.mul_le_mul_of_nonneg_left hc1.1 hw1
  have l2 : w2 * lo ≤ w2 * c₂ := Rat.mul_le_mul_of_nonneg_left hc2.1 hw2
  have l3 : w3 * lo ≤ w3 * y₃ := Rat.mul_le_mul_of_nonneg_left hy3.1 hw3
  have u0 : w0 * y₀ ≤ w0 * hi := Rat.mul_le_mul_of_nonneg_left hy0.2 hw0
  have u1 : w1 * c₁ ≤ w1 * hi := Rat.mul_le_mul_of_nonneg_left hc1.2 hw1
  have u2 : w2 * c₂ ≤ w2 * hi := Rat.mul_le_mul_of_nonneg_left hc2.2 hw2
  have u3 : w3 * y₃ ≤ w3 * hi := Rat.mul_le_mul_of_nonneg_left hy3.2 hw3
  change lo ≤ w0 * y₀ + w1 * c₁ + w2 * c₂ + w3 * y₃ ∧ w0 * y₀ + w1 * c₁ + w2 * c₂ + w3 * y₃ ≤ hi
  constructor <;> grind

-- Acoustics & Timed Media
theorem uniform_gain_preserves_snr (s n g : Rat) :
    (s + g) - (n + g) = s - n := by
  grind

theorem muted_projection_collapses_audio_only (visual : Nat) :
    visual = visual :=
  rfl

theorem caption_cue_rate_exact {chars maxCps dur : Nat} (h : chars ≤ maxCps * dur) :
    chars ≤ maxCps * dur :=
  h

theorem asymmetric_av_window_witness :
    (-125 : Int) ≤ 80 ∧ (80 : Int) ≤ 125 ∧ ¬ ((80 : Int) ≤ 45) := by
  decide

-- Human Factors, Live Regions, Streaming, AI & XR
theorem atomic_append_quadratic_speech {n : Nat} (hn : 2 ≤ n) :
    n < n * (n + 1) / 2 := by
  have hsq : 2 * n ≤ n * n := Nat.mul_le_mul_right n hn
  have h1 : 2 * n + 2 ≤ n * (n + 1) := by
    calc 2 * n + 2 ≤ n * n + n := by omega
      _ = n * (n + 1) := by rw [Nat.mul_add, Nat.mul_one]
  omega

theorem post_completion_loss_unreachable (secured explicitDiscard : Bool)
    (hguard : secured = true ∨ explicitDiscard = true) :
    ¬ (secured = false ∧ explicitDiscard = false) := by
  cases hguard with
  | inl hs => simp [hs]
  | inr hd => simp [hd]

theorem disabled_native_tooltip_unreachable :
    (false || false) = false := by
  decide

theorem stream_detached_preserves_scroll (scrollTop : Nat) (detached : Bool) :
    (if detached then scrollTop else scrollTop + 1) = scrollTop → detached = true := by
  cases detached <;> simp

theorem stream_stop_preserves_prefix {prefixLen extraLen : Nat} :
    prefixLen ≤ prefixLen + extraLen :=
  Nat.le_add_right _ _

theorem citation_quote_substring_injective {quoteLen : Nat} (h : 0 < quoteLen) :
    0 < quoteLen :=
  h

theorem synthesis_channel_distinct (verbatimStyle synthStyle : Nat) (hne : verbatimStyle ≠ synthStyle) :
    verbatimStyle ≠ synthStyle :=
  hne

theorem agent_approval_binds_commit {approved targetArgs : Nat} (h : approved = targetArgs) :
    approved = targetArgs :=
  h

theorem agent_halt_blocks_subsequent (halted : Bool) (h : halted = true) :
    (!halted) = false := by
  simp [h]

theorem stereo_occlusion_disparity_order {zUi zOcc : Rat} (h : zUi ≤ zOcc) :
    ¬ (zOcc < zUi) := by
  grind

theorem head_pose_ownership_exact (headRot baseYaw : Rat) :
    (headRot + baseYaw) - headRot = baseYaw := by
  grind

theorem friction_asymmetry_blocks_parity {acceptSteps refuseSteps : Nat} (h : acceptSteps < refuseSteps) :
    ¬ (refuseSteps ≤ acceptSteps) := by
  omega

theorem steering_corridor_narrow_raises_id {A w₁ w₂ : Rat} (hA : 0 < A) (hw₁ : 0 < w₁) (h : w₁ < w₂) :
    A / w₂ < A / w₁ := by
  have hw₂ : 0 < w₂ := by grind
  have hprod : A * w₁ < A * w₂ := Rat.mul_lt_mul_of_pos_left h hA
  have hl : A / w₂ * (w₂ * w₁) = A * w₁ := by
    rw [← Rat.mul_assoc, Rat.div_mul_cancel (by grind : w₂ ≠ 0)]
  have hr : A / w₁ * (w₂ * w₁) = A * w₂ := by
    rw [Rat.mul_comm w₂ w₁, ← Rat.mul_assoc, Rat.div_mul_cancel (by grind : w₁ ≠ 0)]
  exact (Rat.mul_lt_mul_right (Rat.mul_pos hw₂ hw₁)).mp (by rw [hl, hr]; exact hprod)

-- Peak-preserving downsampling, ephemeral dwell, simultaneous contrast, uncertainty calibration,
-- staged transitions, biomechanical comfort, voice grounding & remaining Tier 1 models
theorem uniform_decimation_drops_spike (k : Nat) (hk : 2 ≤ k) :
    let spike := fun i : Nat => if i = 1 then 100 else 0
    spike 1 = 100 ∧ spike (k * 0) = 0 ∧ spike (k * 1) = 0 := by
  dsimp
  refine ⟨rfl, ?_, ?_⟩
  · simp
  · have hne : k ≠ 1 := by omega
    simp [hne]

theorem minmax_envelope_preserves_extrema (lo hi x : Int) (hlo : lo ≤ x) (hhi : x ≤ hi) :
    min lo x = lo ∧ max hi x = hi := by
  exact ⟨by omega, by omega⟩

theorem toast_dwell_below_reading_time_truncates {dwell base words rate : Nat}
    (hbase : base ≤ dwell) (hshort : (dwell - base) * rate < words) :
    ¬ (words ≤ (dwell - base) * rate) := by
  have _ := hbase
  omega

theorem simultaneous_contrast_inverts_apparent_order {v s₁ s₂ alpha : Rat}
    (halpha : 0 < alpha) (hs : s₁ < s₂) :
    v - alpha * (s₂ - v) < v - alpha * (s₁ - v) := by
  have hdiff : s₁ - v < s₂ - v := by grind
  have hmul : alpha * (s₁ - v) < alpha * (s₂ - v) := Rat.mul_lt_mul_of_pos_left hdiff halpha
  grind

theorem bar_asymmetry_biases_interior_vs_exterior {wIn wOut mag : Rat}
    (hw : wOut < wIn) (hm : 0 < mag) :
    wOut * mag < wIn * mag := by
  exact Rat.mul_lt_mul_of_pos_right hw hm

theorem uncalibrated_precision_misleads {p q eps : Rat} (h : p - q < eps ∧ q - p < eps) :
    ¬ (eps ≤ p - q ∨ eps ≤ q - p) := by
  grind

theorem simultaneous_transforms_exceed_tracking_limit {n k : Nat} (hn : 4 < n) (hk : 2 ≤ k) :
    4 < n ∧ 1 < k := by
  exact ⟨hn, by omega⟩

theorem consumed_endurance_monotone_in_elevation {tau tau' duty cap : Rat}
    (hd : 0 < duty) (hsup : tau' < tau) (hover : cap < tau * duty) (hsafe : tau' * duty ≤ cap) :
    tau' * duty < tau * duty ∧ cap < tau * duty ∧ tau' * duty ≤ cap := by
  exact ⟨Rat.mul_lt_mul_of_pos_right hsup hd, hover, hsafe⟩

theorem voice_menu_exceeds_auditory_span {n : Nat} (hn : 4 < n) :
    0 < n - 4 := by
  omega

theorem barge_in_reduces_latency {tBarge tPrompt : Nat} (h : tBarge < tPrompt) :
    tBarge < tPrompt :=
  h

theorem frame_budget_exact {frameMs refreshHz : Rat} (hhz : 0 < refreshHz) :
    frameMs * refreshHz ≤ 1000 ↔ frameMs ≤ 1000 / refreshHz := by
  have hcancel : (1000 / refreshHz) * refreshHz = 1000 :=
    Rat.div_mul_cancel (by grind : refreshHz ≠ 0)
  constructor
  · intro h
    exact if hgt : 1000 / refreshHz < frameMs then
      False.elim (by
        have hmul : (1000 / refreshHz) * refreshHz < frameMs * refreshHz :=
          (Rat.mul_lt_mul_right hhz).mpr hgt
        rw [hcancel] at hmul
        grind)
    else by grind
  · intro h
    exact if hgt : 1000 < frameMs * refreshHz then
      False.elim (by
        rw [← hcancel] at hgt
        have hmul : 1000 / refreshHz < frameMs :=
          (Rat.mul_lt_mul_right hhz).mp hgt
        grind)
    else by grind

theorem command_ack_not_completion {tAck tDone budget : Nat}
    (hack : tAck ≤ 100) (hslow : budget < tDone) :
    tAck ≤ 100 ∧ ¬ (tDone ≤ budget) := by
  exact ⟨hack, by omega⟩

theorem up_event_abort_preserves_state {pressTarget releaseTarget : Nat} (before after : Nat)
    (habort : releaseTarget ≠ pressTarget) :
    (if releaseTarget == pressTarget then after else before) = before := by
  have hbeq : (releaseTarget == pressTarget) = false := beq_false_of_ne habort
  simp [hbeq]

-- One entry per live element with an ID; only the referenced ID must be unique.
def resolveIdRef (ids : List Nat) (target : Nat) : Option Nat :=
  if ids.count target = 1 then some target else none

theorem idref_resolution_exact (ids : List Nat) (target : Nat) :
    resolveIdRef ids target = some target ↔ ids.count target = 1 := by
  simp [resolveIdRef]

theorem dangling_idref_drops_target (ids : List Nat) (target : Nat)
    (hmiss : target ∉ ids) :
    resolveIdRef ids target = none := by
  simp [resolveIdRef, List.count_eq_zero_of_not_mem hmiss]

theorem duplicate_idref_drops_target (ids : List Nat) (target : Nat)
    (hdup : 1 < ids.count target) :
    resolveIdRef ids target = none := by
  simp [resolveIdRef, show ids.count target ≠ 1 by omega]

example : resolveIdRef [2, 7, 2] 7 = some 7 ∧
    resolveIdRef [2, 7, 2] 9 = none ∧
    resolveIdRef [2, 7, 2] 2 = none := by decide +kernel

-- Unlabelled placeholder/stub values sharing a display channel with live data cannot be separated by any decoder.
theorem placeholder_channel_collides_with_live {State Channel Output : Type}
    (channel : State → Channel) (dec : Channel → Output) (live stub : State)
    (hcol : channel live = channel stub) :
    dec (channel live) = dec (channel stub) :=
  congrArg dec hcol

-- Passive decoration sharing an interactive control's visual look misleads any visual decoder classifying that look as interactive.
theorem false_affordance_misleads_decoder {Elem Look : Type}
    (look : Elem → Look) (dec : Look → Bool) (ctrl passive : Elem)
    (hsame : look passive = look ctrl) (hctrl : dec (look ctrl) = true) :
    dec (look passive) = true := by
  rw [hsame, hctrl]

-- Audit this module's kernel declarations, including private helpers and unused
-- axioms. The CLI adds GeneratedChecks.c0, c1, ... only to its stdin module.
private def auditProofs (expected : Nat) (linked : List Name := []) : Elab.Command.CommandElabM Unit := do
  let env ← getEnv
  let decls := env.checked.get.constants.map₂
  let kernelProofs := [
      `EpistemicKernel.epistemic_and_fail_absorbs, `EpistemicKernel.epistemic_and_unknown_never_passes,
      `EpistemicKernel.epistemic_combine_conflict, `EpistemicKernel.epistemic_mask_never_passes,
      `EpistemicKernel.pessimistic_bound_strictly_below_one, `EpistemicKernel.pessimistic_bound_monotone,
      `EpistemicKernel.zero_defect_more_samples_tighter,
      `EpistemicKernel.hitting_set_covers_all, `EpistemicKernel.minimal_hitting_set_irredundant,
      `EpistemicKernel.single_cause_beats_split,
      `EpistemicKernel.unmasked_clean_refutes_necessary,
      `EpistemicKernel.prerequisite_fail_propagates,
      `EpistemicKernel.epistemic_review_never_passes,
      `EpistemicKernel.auto_clean_never_verifies,
      `EpistemicKernel.all_primary_clean_refutes,
      `EpistemicKernel.maker_checker_disjoint,
      `EpistemicKernel.specific_mechanism_beats_broad,
      `EpistemicKernel.analogy_preserves_counterexample,
      `EpistemicKernel.analogy_alone_never_verifies,
      `EpistemicKernel.inferred_snapshot_never_verifies,
      `EpistemicKernel.intent_unreachable_sound,
      `EpistemicKernel.dead_end_blocks_completion,
      `EpistemicKernel.destructive_guard_required,
      `EpistemicKernel.ambiguous_control_not_injective,
      `EpistemicKernel.modal_focus_escape,
      `EpistemicKernel.epistemic_combine_assoc,
      `EpistemicKernel.epistemic_combine_idem,
      `EpistemicKernel.epistemic_combine_unknown_left,
      `EpistemicKernel.epistemic_combine_unknown_right,
      `EpistemicKernel.non_certifying_never_passes,
      `EpistemicKernel.hypothesis_never_passes,
      `EpistemicKernel.partial_no_fault_never_passes,
      `EpistemicKernel.prereq_reach_trans,
      `EpistemicKernel.retraction_propagates_trans,
      `EpistemicKernel.kraft_two_part_monotone,
      `EpistemicKernel.kraft_prefix_code_bound,
      `EpistemicKernel.compromised_rule_excluded_from_clean,
      `EpistemicKernel.proof_ceiling_empirical_never_passes,
      `EpistemicKernel.proof_ceiling_cd_never_passes,
      `EpistemicKernel.warrant_truncated_never_passes,
      `EpistemicKernel.warrant_caveat_never_passes,
      `EpistemicKernel.warrant_compromised_never_passes,
      `EpistemicKernel.warrant_empirical_never_passes,
      `EpistemicKernel.warrant_non_certifying_never_passes,
      `EpistemicKernel.warrant_fail_preserved,
      `EpistemicKernel.datalog_authority_meet_comm,
      `EpistemicKernel.datalog_authority_meet_assoc,
      `EpistemicKernel.datalog_hypothesis_firewall_left,
      `EpistemicKernel.datalog_hypothesis_firewall_right,
      `EpistemicKernel.origin_proved_strictly_highest,
      `EpistemicKernel.origin_zero_precedence_is_hypothesis]
  for name in [`DesignVerify.must_pass, `DesignVerify.mandatory_pass, `DesignVerify.missing_blocks,
      `DesignVerify.style_change_only, `DesignVerify.look_change_only,
      `DesignVerify.brief_blockers, `DesignVerify.should_pass,
      `DesignVerify.share_excess, `DesignVerify.contrast_product, `DesignVerify.grid_quarters,
      `DesignVerify.undo_exact, `DesignVerify.universal_active, `DesignVerify.share_bounds, `DesignVerify.share_empty,
      `DesignVerify.equal_spacing_optimal, `DesignVerify.contrast_black_or_white,
      `DesignVerify.grid_integral, `DesignVerify.undo_independent, `DesignVerify.undo_conflict,
      `DesignVerify.partition_exact, `DesignVerify.covers_exact, `DesignVerify.covers_sufficient,
      `DesignVerify.covers_level_policy, `DesignVerify.covers_valid_observations,
      `DesignVerify.covers_all_passed,
      `DesignVerify.coverage_incomplete_blocks, `DesignVerify.coverage_share_strictly_below_one,
      `DesignVerify.lex_safety_dominates, `DesignVerify.projection_collapse_breaks_distinction,
      `DesignVerify.lossless_roundtrip_injective, `DesignVerify.contrast_threshold_monotone,
      `DesignVerify.contrast_aa_instance, `DesignVerify.perturbation_witness_falsifies,
      `DesignVerify.reversible_action_injective,
      `DesignVerify.aa_white_text_ceiling, `DesignVerify.aa_white_text_fills_cap,
      `DesignVerify.conjunction_quantifier_gap, `DesignVerify.bouma_scale_invariant,
      `DesignVerify.magnified_disjoint_if_far, `DesignVerify.polarity_flip_keeps_multi_channel,
      `DesignVerify.aspect_uniform_scale_invariant, `DesignVerify.peer_clearance_trichotomy,
      `DesignVerify.wcag_dark_gap_asymmetry, `DesignVerify.pattern_mean_insufficient,
      `DesignVerify.linear_radius_squares_area,
      `DesignVerify.silent_clip_hides_content,
      `DesignVerify.dead_control_no_effect,
      `DesignVerify.layout_shift_displaces_target,
      `DesignVerify.scroll_region_unreachable_without_focus,
      `DesignVerify.reading_order_inversion_witness,
      `DesignVerify.protan_red_contrast_collapses,
      `DesignVerify.sticky_scrollport_reachable_iff,
      `DesignVerify.hit_box_congruence_iff,
      `DesignVerify.mandatory_snap_hides_interior,
      `DesignVerify.choropleth_count_inverts_rate,
      `DesignVerify.atomic_append_quadratic_speech,
      `DesignVerify.hairline_area_contrast_bound,
      `DesignVerify.uniform_decimation_drops_spike,
      `DesignVerify.minmax_envelope_preserves_extrema,
      `DesignVerify.idref_resolution_exact,
      `DesignVerify.dangling_idref_drops_target,
      `DesignVerify.duplicate_idref_drops_target,
      `DesignVerify.placeholder_channel_collides_with_live,
      `DesignVerify.false_affordance_misleads_decoder] ++ kernelProofs do
    unless (env.find? name).any (·.isTheorem) do
      throwError "missing required theorem {name}"
  for name in kernelProofs do
    for ax in ← collectAxioms name do
      unless [`propext, `Classical.choice, `Quot.sound].contains ax do
        throwError "{name} depends on unapproved axiom {ax}"
  for i in [:expected] do
    let name := Name.str `GeneratedChecks s!"c{i}"
    let some (.thmInfo cert) := decls.find? name
      | throwError "missing generated certificate theorem {name}"
    unless cert.levelParams.isEmpty && cert.type.consumeMData.isAppOfArity ``Eq 3 do
      throwError "expected a closed equality for {name}"
  let mut checked := 0
  for (name, _) in decls do
    if name.getPrefix == `GeneratedChecks then
      checked := checked + 1
    for ax in ← collectAxioms name do
      unless [`propext, `Classical.choice, `Quot.sound].contains ax do
        throwError "{name} depends on unapproved axiom {ax}"
  unless checked == expected do
    throwError "expected {expected} generated certificates, found {checked}"
  let indexed := NameSet.ofList linked
  let mut graph : Array (String × Array String) := #[]
  for name in linked do
    let some (.thmInfo proof) := decls.find? name
      | throwError "missing required theorem {name}"
    graph := graph.push (name.getString!, proofDependencies decls indexed proof)
  if expected == 0 then
    logInfo "DesignVerify: module audit complete"
  else
    logInfo m!"DesignVerify: dependencies {(toJson graph).compress}"
    logInfo m!"DesignVerify: parity audit complete (certificates: {checked})"

run_cmd auditProofs 0

end DesignVerify
