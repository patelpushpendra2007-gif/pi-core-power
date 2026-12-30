// Writes the decompiled C of every non-library function to a file.
// @category CTF-Forge
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;
import java.io.PrintWriter;

public class Decompile extends GhidraScript {
  @Override
  public void run() throws Exception {
    String[] args = getScriptArgs();
    String filter = args.length > 1 ? args[1] : "";
    DecompInterface decompiler = new DecompInterface();
    decompiler.openProgram(currentProgram);
    try (PrintWriter out = new PrintWriter(args[0])) {
      for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
        if (monitor.isCancelled()) break;
        if (f.isThunk() || f.isExternal()) continue;
        if (!filter.isEmpty() && !f.getName().contains(filter)) continue;
        DecompileResults r = decompiler.decompileFunction(f, 60, monitor);
        if (r.getDecompiledFunction() != null) {
          out.println("// " + f.getName() + " @ " + f.getEntryPoint());
          out.println(r.getDecompiledFunction().getC());
        }
      }
    }
  }
}
