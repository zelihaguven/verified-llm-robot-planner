# src/execution/

Doğrulanmış planın Behavior Tree ile deterministik yürütülmesi (`py_trees`).

- `bt_executor.py`: `build_tree(steps, world)` plandan ağacı kurar, `execute(steps, world)` çalıştırır ve `ExecutionResult` döndürür. Her adım "zaten sağlandı mı? sağlanmadıysa yap" kalıbıyla sarılır; kök hafızalı bir Sequence'tir. Bir adım başarısız olursa yürütme durur, başarısız adım ve nedeni döner.

Ayrıntılar ve örnek: README 04 ve 07 ("Örnek: bir planı Behavior Tree ile çalıştırma").
