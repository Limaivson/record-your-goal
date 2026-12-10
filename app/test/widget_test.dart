import 'package:flutter_test/flutter_test.dart';
import 'package:record_your_goal_app/main.dart';
import 'package:record_your_goal_app/services/vpn_service.dart';

void main() {
  testWidgets('Renderiza tela inicial do Record Your Goal', (tester) async {
    final vpn = VpnService();
    await tester.pumpWidget(RecordYourGoalApp(vpn: vpn));
    expect(find.text('⚽ Record Your Goal'), findsOneWidget);
    expect(find.text('Lances'), findsOneWidget);
    expect(find.text('Grupos'), findsOneWidget);
    expect(find.text('Banners'), findsOneWidget);
    expect(find.text('VPN'), findsOneWidget);
  });
}
