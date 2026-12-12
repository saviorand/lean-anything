
namespace Proofs

theorem clamp_eq_reference (x lo hi : Int) : Port.clamp x lo hi = Reference.clamp x lo hi := rfl

theorem describe_eq_reference (n : Int) : Port.describe n = Reference.describe n := rfl

end Proofs
