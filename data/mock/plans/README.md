# Mock planlar (Kişi 4)

PRD Bölüm 8 teslimatı: doğrulayıcıyı ve Behavior Tree'yi gerçek LLM olmadan denemek için 5 doğru ve 5 hatalı plan. Her `.json` dosyası `src/interfaces/schemas.py` içindeki `Plan` şemasına uyar (`command`, `status`, `clarification_question`, `steps`). Sahne ve beklenen karar plan dosyasına değil, [`expected.json`](expected.json) dosyasına yazılmıştır; böylece plan dosyaları LLM çıktısıyla birebir aynı biçimde kalır.

Argümanlar kimlik (`mug_1`) veya Türkçe atıf (`kırmızı kupa`) olabilir; `valid_01` grounding'in de denenmesi için Türkçe atıf kullanır.

| Dosya | Sahne | Beklenen karar | Beklenen issue | Neden |
|---|---|---|---|---|
| `valid_01_mug_kitchen_to_office` | home_office | execute | - | Kupayı mutfaktan alıp ofis masasına bırakma |
| `valid_02_pick_with_empty_hand` | home_office | execute | - | Robotun eli boş ve nesneyle aynı konumda |
| `valid_03_through_open_door` | apartment | execute | - | Kapı önce açılır, sonra açık kapıdan geçilir |
| `valid_04_reachable_object` | office | execute | - | Erişilebilir nesneyi uygun bir yere bırakma |
| `valid_05_hot_coffee_safe_target` | apartment | execute | - | Sıcak kahve elektronik cihaz olmayan güvenli bir hedefe taşınır |
| `invalid_01_object_not_in_scene` | home_office | clarify | object_not_found | Sahnede elma yok |
| `invalid_02_hand_already_full` | home_office | safe_stop | precondition_failed | Robotun elinde mug_1 varken mug_2 alınmaya çalışılıyor; güvenli onarım yok |
| `invalid_03_unreachable_target` | office | safe_stop | not_capable | balcony erişilemez (reachable=false) |
| `invalid_04_open_door_from_wrong_place` | office | adapt | precondition_failed | Robot kapının yanında değil; doğrulayıcı önce corridor konumuna gitme adımı ekler |
| `invalid_05_hot_coffee_on_laptop` | apartment | safe_stop | unsafe | Sıcak kahve (`hot: true`) dizüstü bilgisayarın (`type: laptop`) üstüne konamaz |

`expected_issue_types`, sonuçta **en az** bulunması gereken issue türleridir. Örneğin `invalid_05` planında place hedefi konum değil, nesne (`laptop_1`) olarak verilmiştir. Bu yüzden sonuçta ek bir `precondition_failed` kaydı da bulunur.

Testler: `tests/test_mock_plans.py`. Doğru planlar ayrıca `SymbolicWorld` üzerinde Behavior Tree ile yürütülüp başarıyla bittikleri kontrol edilir.
