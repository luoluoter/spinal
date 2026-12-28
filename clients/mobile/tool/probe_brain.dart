import 'package:body_mobile/brain/brain_mcp.dart';

Future<void> main() async {
  final m = BrainMcp('http://127.0.0.1:8767/mcp');
  try {
    await m.open();
    final list = (await m.call('list_organs'))['devices'] as List;
    print("registered ${BrainMcp.registeredIds({"devices": list}).length}");
    print('available ${(await m.capabilities()).length}');
    print('apps ${(await m.call("app_library_list"))["apps"].length}');
  } finally {
    await m.close();
  }
}
