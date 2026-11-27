# Records docs/demo.gif with VHS (https://github.com/charmbracelet/vhs):
#   vhs docs/demo.tape
# Uses the recorded "before/after cleanup" fixtures, so it shows a realistic
# messy system and never touches the real one (clean is simulated in fixtures mode).

Output docs/demo.gif
Set Shell bash
Set FontSize 15
Set Width 1150
Set Height 760
Set TypingSpeed 45ms

Hide
Type "FX=tests/fixtures/before-cleanup; snap-orphans() { python3 snap_orphans.py \"$@\" --fixtures \"$FX\"; }; clear"
Enter
Show

Type "snap-orphans"
Sleep 400ms
Enter
Sleep 5s

Type "snap-orphans clean --only runtimes,snapshots"
Enter
Sleep 2s
Type "y"
Enter
Sleep 1s
Type "y"
Enter
Sleep 3s

Hide
Type "FX=tests/fixtures/after-cleanup; clear"
Enter
Show
Type "snap-orphans"
Enter
Sleep 4s
